"""BIND A REVIEWED LOCATED HOLE FEATURE TO THE SOURCE ADDRESS IT WAS READ FROM.

WHAT THIS IS, AND WHY IT HAD TO EXIST
=====================================
A reviewed connection plate can carry an explicit set of hole centres — the "located hole
feature" the page-9 drawing prints as `HOLE FEATURE: 4 × Ø22 PLATE VOID` with
`HOLE FEATURE SOURCE: SELBY-C1136 PAGE 9`. Until now those numbers were taken from the review
answer VERBATIM: the only checks were shape, plate containment, count and duplicate rules. No
layer compared them with the address the reviewer said they came from. A reviewer could therefore
apply page-5 numbers to the page-9 connection (or alter a diameter or a centre in place) and the
artifact would still label them page 9, because the printed page/drawing are server-derived while
the numbers are not.

This module is the BINDING CONTRACT that closes that gap. A located hole feature must name the
source it was read from — document SHA-256, drawing identity, page, and the VIEW (detail
reference) — and the recorded evidence that places it: the plate's own two dimension chains.
The caller supplies the SERVER's own recorded address; this module refuses every disagreement.

THE DIAMETER LIMIT, STATED PLAINLY
==================================
The page-9 capture records the call-out as a bolt-shaped observation (`bolts[].size == "22"`).
That is a nominal designation, NEVER a hole diameter, and this module does not read it. The
capture therefore contains no machine-readable numeric diameter at all. What this contract can
prove is that the applied diameter and centres are the ones the declared source evidence states,
that the chains place exactly those centres on the recorded plate, and that the declared address
is the server's own. It cannot independently re-derive a diameter from the capture; a reviewer who
alters the declaration and the applied value together is not caught by this record. That
limitation is recorded here rather than papered over.

THE CALLOUT IS EVIDENCE, NOT A VALUE
====================================
`source_callout` is WHAT the drawing prints (`4 X 22`), transcribed by the reviewer. It is
carried verbatim (trimmed, never re-cased or re-spaced) and is never parsed into a diameter, a
bolt size, a grade or a drilling instruction. The reviewed `diameter_mm` and `centres` are the
reviewer's INTERPRETATION of that callout. Keeping the two in one record, side by side, means the
audit can say both what was read and what a human decided — and say plainly that the second was
not machine-verified against the first.

WHAT IT DOES NOT DO: no I/O, no database, no model, no geometry, no drawing. It reads no capture
and invents no value. `resolve_hole_placement` is used only as arithmetic over the reviewer's OWN
declared chains, to prove the declared centres are the ones those chains place.
"""
from __future__ import annotations

import dataclasses
import re
from collections.abc import Mapping, Sequence
from typing import Any

from app.cad_engine.source_address import (
    ADDRESS_DETAIL_REFERENCE,
    ADDRESS_DOCUMENT_SHA256,
    ADDRESS_DRAWING_ID,
    ADDRESS_DRAWING_NUMBER,
    ADDRESS_PAGE_NUMBER,
    ADDRESS_REVISION,
    FEATURE_HOLE,
    MATCH_EXACT,
    MATCH_NORMALISED,
    MATCH_SHA,
    MISSING_RECORDED_SKIPS,
    AddressRule,
    FeatureEvidence,
    SourceAddress,
    address_reasons,
)
from app.cad_engine.plate_hole_detail import (
    DATUM_ORIGINS,
    PlateHoleDetail,
    resolve_hole_placement,
)

__all__ = [
    "HOLE_BINDING_MISSING",
    "HOLE_BINDING_MALFORMED",
    "HOLE_BINDING_SOURCE_CALLOUT_MISSING",
    "HOLE_BINDING_SOURCE_SHA_UNAVAILABLE",
    "HOLE_BINDING_SOURCE_SHA_MISMATCH",
    "HOLE_BINDING_DRAWING_MISMATCH",
    "HOLE_BINDING_PAGE_MISMATCH",
    "HOLE_BINDING_DETAIL_REFERENCE_MISMATCH",
    "HOLE_BINDING_DRAWING_NUMBER_MISMATCH",
    "HOLE_BINDING_REVISION_MISMATCH",
    "HOLE_BINDING_PLATE_MISSING",
    "HOLE_BINDING_PLATE_MISMATCH",
    "HOLE_BINDING_QUANTITY_MISMATCH",
    "HOLE_BINDING_DIAMETER_MISMATCH",
    "HOLE_BINDING_CENTRES_MISMATCH",
    "HOLE_BINDING_CHAINS_DO_NOT_PLACE_THE_FEATURE",
    "HOLE_BINDING_REASONS",
    "BINDING_KEY",
    "HoleFeatureSourceBinding",
    "HoleFeatureBindingRefused",
    "binding_from_answer",
    "binding_reasons",
]

#: The key a located-hole answer carries its source binding under. It lives INSIDE the
#: ANSWER_HOLES_VALUE answer so the binding travels with the values it is about, and it is
#: removed before the answer is written onto the 7W supplement's `holes` field.
BINDING_KEY = "source_binding"


class HoleFeatureBindingRefused(ValueError):
    """A reviewed located hole feature that does not bind to its recorded source.

    Carries the named `reasons` so a caller can report WHICH part of the binding failed
    (address, hash, plate, chains, or the values themselves) rather than a single string.
    """

    def __init__(self, reasons: Sequence[str], detail: str = "") -> None:
        self.reasons = tuple(reasons)
        message = "the reviewed located hole feature does not bind to the recorded source: " \
                  + ", ".join(self.reasons)
        if detail:
            message = f"{message} ({detail})"
        super().__init__(message)

HOLE_BINDING_MISSING = "HOLE_BINDING_MISSING"
HOLE_BINDING_MALFORMED = "HOLE_BINDING_MALFORMED"
#: A located feature whose reviewer did not transcribe WHAT the drawing prints. The callout is
#: evidence of what was read; without it the interpretation has nothing to be an interpretation of.
HOLE_BINDING_SOURCE_CALLOUT_MISSING = "HOLE_BINDING_SOURCE_CALLOUT_MISSING"
HOLE_BINDING_SOURCE_SHA_UNAVAILABLE = "HOLE_BINDING_SOURCE_SHA_UNAVAILABLE"
HOLE_BINDING_SOURCE_SHA_MISMATCH = "HOLE_BINDING_SOURCE_SHA_MISMATCH"
HOLE_BINDING_DRAWING_MISMATCH = "HOLE_BINDING_DRAWING_MISMATCH"
HOLE_BINDING_PAGE_MISMATCH = "HOLE_BINDING_PAGE_MISMATCH"
HOLE_BINDING_DETAIL_REFERENCE_MISMATCH = "HOLE_BINDING_DETAIL_REFERENCE_MISMATCH"
HOLE_BINDING_DRAWING_NUMBER_MISMATCH = "HOLE_BINDING_DRAWING_NUMBER_MISMATCH"
HOLE_BINDING_REVISION_MISMATCH = "HOLE_BINDING_REVISION_MISMATCH"
HOLE_BINDING_PLATE_MISSING = "HOLE_BINDING_PLATE_MISSING"
HOLE_BINDING_PLATE_MISMATCH = "HOLE_BINDING_PLATE_MISMATCH"
HOLE_BINDING_QUANTITY_MISMATCH = "HOLE_BINDING_QUANTITY_MISMATCH"
HOLE_BINDING_DIAMETER_MISMATCH = "HOLE_BINDING_DIAMETER_MISMATCH"
HOLE_BINDING_CENTRES_MISMATCH = "HOLE_BINDING_CENTRES_MISMATCH"
HOLE_BINDING_CHAINS_DO_NOT_PLACE_THE_FEATURE = "HOLE_BINDING_CHAINS_DO_NOT_PLACE_THE_FEATURE"

HOLE_BINDING_REASONS = (
    HOLE_BINDING_MISSING,
    HOLE_BINDING_MALFORMED,
    HOLE_BINDING_SOURCE_CALLOUT_MISSING,
    HOLE_BINDING_SOURCE_SHA_UNAVAILABLE,
    HOLE_BINDING_SOURCE_SHA_MISMATCH,
    HOLE_BINDING_DRAWING_MISMATCH,
    HOLE_BINDING_PAGE_MISMATCH,
    HOLE_BINDING_DETAIL_REFERENCE_MISMATCH,
    HOLE_BINDING_DRAWING_NUMBER_MISMATCH,
    HOLE_BINDING_REVISION_MISMATCH,
    HOLE_BINDING_PLATE_MISSING,
    HOLE_BINDING_PLATE_MISMATCH,
    HOLE_BINDING_QUANTITY_MISMATCH,
    HOLE_BINDING_DIAMETER_MISMATCH,
    HOLE_BINDING_CENTRES_MISMATCH,
    HOLE_BINDING_CHAINS_DO_NOT_PLACE_THE_FEATURE,
)

_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_TOLERANCE_MM = 1e-6

_REQUIRED_KEYS = frozenset({
    "document_sha256",
    "drawing_id",
    "page_number",
    "detail_reference",
    "quantity",
    "diameter_mm",
    "centres",
    "chain_along_length_mm",
    "chain_along_width_mm",
    "plate_along_length_mm",
    "plate_along_width_mm",
})
_OPTIONAL_KEYS = frozenset({"drawing_number", "revision", "datum_origin", "source_callout"})


def _text(value: Any, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be a non-blank string (got {value!r}).")
    return " ".join(value.split())


def _optional_text(value: Any, name: str) -> str | None:
    if value is None:
        return None
    return _text(value, name)


def _literal(value: Any, name: str) -> str | None:
    """A LITERAL transcription as a reviewer read it: trimmed, never re-cased or re-spaced.

    Unlike `_text` this does not collapse internal whitespace: a callout is quoted evidence,
    and normalising it would edit the very thing being recorded.
    """
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError(f"{name} must be a string (got {value!r}).")
    text = value.strip()
    return text or None


def _number(value: Any, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be a real number (got {value!r}).")
    number = float(value)
    if number != number or number in (float("inf"), float("-inf")):
        raise ValueError(f"{name} must be finite (got {value!r}).")
    return number


def _positive_int(value: Any, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValueError(f"{name} must be a positive whole number (got {value!r}).")
    return value


def _chain(value: Any, name: str) -> tuple[float, ...]:
    if isinstance(value, (str, bytes)) or not isinstance(value, Sequence):
        raise ValueError(f"{name} must be a sequence of segment lengths (got {value!r}).")
    segments = tuple(_number(segment, f"{name} segment") for segment in value)
    if not segments:
        raise ValueError(f"{name} must hold at least one segment.")
    if any(segment <= 0 for segment in segments):
        raise ValueError(f"{name} segments must be positive (got {value!r}).")
    return segments


def _centres(value: Any) -> tuple[tuple[float, float], ...]:
    if isinstance(value, (str, bytes)) or not isinstance(value, Sequence) or not value:
        raise ValueError(
            "centres must be a non-empty sequence of [along_length_mm, along_width_mm] pairs "
            f"(got {value!r}).")
    centres: list[tuple[float, float]] = []
    for index, pair in enumerate(value, start=1):
        if isinstance(pair, (str, bytes)) or not isinstance(pair, Sequence) or len(pair) != 2:
            raise ValueError(f"centres entry {index} must be a two-number pair (got {pair!r}).")
        centres.append((_number(pair[0], f"centres entry {index} along_length_mm"),
                        _number(pair[1], f"centres entry {index} along_width_mm")))
    return tuple(centres)


def _same_centres(left: Sequence[Sequence[float]], right: Sequence[Sequence[float]]) -> bool:
    left_sorted = sorted((float(x), float(y)) for x, y in left)
    right_sorted = sorted((float(x), float(y)) for x, y in right)
    if len(left_sorted) != len(right_sorted):
        return False
    return all(abs(a[0] - b[0]) <= _TOLERANCE_MM and abs(a[1] - b[1]) <= _TOLERANCE_MM
               for a, b in zip(left_sorted, right_sorted))


#: This contract's address rules, in the order its refusal tuple has always had them.
_ADDRESS_RULES = (
    AddressRule(ADDRESS_DOCUMENT_SHA256, HOLE_BINDING_SOURCE_SHA_MISMATCH, MATCH_SHA,
                unavailable=HOLE_BINDING_SOURCE_SHA_UNAVAILABLE),
    AddressRule(ADDRESS_DRAWING_ID, HOLE_BINDING_DRAWING_MISMATCH, MATCH_NORMALISED),
    AddressRule(ADDRESS_PAGE_NUMBER, HOLE_BINDING_PAGE_MISMATCH, MATCH_EXACT),
    AddressRule(ADDRESS_DETAIL_REFERENCE, HOLE_BINDING_DETAIL_REFERENCE_MISMATCH,
                MATCH_NORMALISED),
    AddressRule(ADDRESS_DRAWING_NUMBER, HOLE_BINDING_DRAWING_NUMBER_MISMATCH,
                MATCH_NORMALISED, MISSING_RECORDED_SKIPS),
    AddressRule(ADDRESS_REVISION, HOLE_BINDING_REVISION_MISMATCH,
                MATCH_NORMALISED, MISSING_RECORDED_SKIPS),
)


@dataclasses.dataclass(frozen=True)
class HoleFeatureSourceBinding:
    """What the reviewer says the source STATES for one located hole feature.

    Every field is a statement about the source location and the source's own values. `centres`
    are `(along_length_mm, along_width_mm)` in the same convention
    `plate_hole_detail.resolve_hole_placement()` returns. The two chains must close on
    `plate_along_length_mm` / `plate_along_width_mm`, which must in turn be the plate the caller
    is actually cutting.
    """
    document_sha256: str
    drawing_id: str
    page_number: int
    detail_reference: str
    quantity: int
    diameter_mm: float
    centres: tuple[tuple[float, float], ...]
    chain_along_length_mm: tuple[float, ...]
    chain_along_width_mm: tuple[float, ...]
    plate_along_length_mm: float
    plate_along_width_mm: float
    drawing_number: str | None = None
    revision: str | None = None
    #: The end the source STATES its chain is measured from, or None when it states none.
    #: Only an asymmetric chain needs it; a symmetric chain is datum-independent arithmetic.
    datum_origin: str | None = None
    #: WHAT the drawing prints for this feature, transcribed by the reviewer — e.g. `4 X 22`.
    #: It is quoted evidence, never parsed into a diameter and never derived from the AI
    #: `bolts[].size` observation. The reviewed diameter/centres are the reviewer's
    #: INTERPRETATION of this callout, and this record keeps the two distinct.
    source_callout: str | None = None

    @property
    def source_address(self) -> SourceAddress:
        """The documented source terms this binding declares. Absent terms stay absent."""
        return SourceAddress(
            drawing_id=self.drawing_id,
            page_number=self.page_number,
            detail_reference=self.detail_reference,
            document_sha256=self.document_sha256,
            drawing_number=self.drawing_number,
            revision=self.revision,
        )

    def address_evidence(self) -> FeatureEvidence:
        """This feature's declared source location, tagged as a hole feature.

        Address only: it carries no diameter, centre, callout or verdict.
        """
        return FeatureEvidence(feature_kind=FEATURE_HOLE, source_address=self.source_address)


def binding_from_answer(answer: Any) -> HoleFeatureSourceBinding | None:
    """The binding a located-hole answer carries, or None when it carries none.

    A binding that is present but does not hold together raises `ValueError` — it is never
    partially read and never repaired. An absent binding returns None; whether that is a refusal
    is the caller's decision, because only the caller knows whether the answer is located.
    """
    if not isinstance(answer, Mapping):
        raise ValueError(f"a hole answer must be a mapping (got {answer!r}).")
    raw = answer.get(BINDING_KEY)
    if raw is None:
        return None
    if not isinstance(raw, Mapping):
        raise ValueError(
            f"{BINDING_KEY} must be a mapping naming the source the feature was read from "
            f"(got {raw!r}).")
    keys = set(raw)
    unknown = sorted(keys - _REQUIRED_KEYS - _OPTIONAL_KEYS)
    missing = sorted(_REQUIRED_KEYS - keys)
    if unknown:
        raise ValueError(f"{BINDING_KEY} carries unrecognised keys {unknown}.")
    if missing:
        raise ValueError(f"{BINDING_KEY} is missing required keys {missing}.")

    sha = _text(raw["document_sha256"], "document_sha256").lower()
    if not _SHA256.match(sha):
        raise ValueError(
            f"document_sha256 must be a lower-case SHA-256 hex digest (got {sha!r}).")
    datum_origin = raw.get("datum_origin")
    if datum_origin is not None:
        datum_origin = _text(datum_origin, "datum_origin").upper()
        if datum_origin not in DATUM_ORIGINS:
            raise ValueError(
                f"datum_origin must be one of {list(DATUM_ORIGINS)} or absent "
                f"(got {datum_origin!r}).")
    return HoleFeatureSourceBinding(
        document_sha256=sha,
        drawing_id=_text(raw["drawing_id"], "drawing_id"),
        page_number=_positive_int(raw["page_number"], "page_number"),
        detail_reference=_text(raw["detail_reference"], "detail_reference"),
        quantity=_positive_int(raw["quantity"], "quantity"),
        diameter_mm=_number(raw["diameter_mm"], "diameter_mm"),
        centres=_centres(raw["centres"]),
        chain_along_length_mm=_chain(raw["chain_along_length_mm"], "chain_along_length_mm"),
        chain_along_width_mm=_chain(raw["chain_along_width_mm"], "chain_along_width_mm"),
        plate_along_length_mm=_number(raw["plate_along_length_mm"], "plate_along_length_mm"),
        plate_along_width_mm=_number(raw["plate_along_width_mm"], "plate_along_width_mm"),
        drawing_number=_optional_text(raw.get("drawing_number"), "drawing_number"),
        revision=_optional_text(raw.get("revision"), "revision"),
        datum_origin=datum_origin,
        source_callout=_literal(raw.get("source_callout"), "source_callout"),
    )


def binding_reasons(
    binding: HoleFeatureSourceBinding,
    *,
    feature_quantity: Any,
    feature_diameter_mm: Any,
    feature_centres: Any,
    recorded_drawing_id: Any,
    recorded_page: Any,
    recorded_detail_reference: Any,
    recorded_drawing_number: Any = None,
    recorded_revision: Any = None,
    server_document_sha256: Any = None,
    plate_along_length_mm: Any = None,
    plate_along_width_mm: Any = None,
) -> tuple[str, ...]:
    """Why this reviewed feature does NOT bind to the recorded source, or `()`.

    Fail-closed and total: a missing recorded address is refused exactly as a conflicting one is,
    because a feature cannot be bound to an address nobody recorded. `server_document_sha256` is
    the SERVER's recorded hash (never the caller's claim); when the server holds none the binding
    cannot be proven and is refused.

    The REVIEWED feature values (`feature_*`) and the RECORDED plate dimensions are the caller's
    own; the chains are resolved only against those dimensions, never against the binding's
    self-declaration.
    """
    reasons: list[str] = []

    # WHAT THE REVIEWER READ. A located feature with no transcribed callout has no evidence
    # the interpretation is an interpretation OF anything, so it is refused.
    if not binding.source_callout:
        reasons.append(HOLE_BINDING_SOURCE_CALLOUT_MISSING)

    # WHICH RECORDED SOURCE this feature belongs to. The shared comparator applies THIS
    # contract's own rules: fail-closed on the recorded drawing/page/view, collapse+casefold on
    # drawing/view references, and compare an optional number/revision only when both sides
    # state one. An address match says nothing about the values checked below.
    reasons.extend(address_reasons(
        {
            ADDRESS_DOCUMENT_SHA256: binding.document_sha256,
            ADDRESS_DRAWING_ID: binding.drawing_id,
            ADDRESS_PAGE_NUMBER: binding.page_number,
            ADDRESS_DETAIL_REFERENCE: binding.detail_reference,
            ADDRESS_DRAWING_NUMBER: binding.drawing_number,
            ADDRESS_REVISION: binding.revision,
        },
        {
            ADDRESS_DOCUMENT_SHA256: server_document_sha256,
            ADDRESS_DRAWING_ID: recorded_drawing_id,
            ADDRESS_PAGE_NUMBER: recorded_page,
            ADDRESS_DETAIL_REFERENCE: recorded_detail_reference,
            ADDRESS_DRAWING_NUMBER: recorded_drawing_number,
            ADDRESS_REVISION: recorded_revision,
        },
        _ADDRESS_RULES,
    ))

    if plate_along_length_mm is None or plate_along_width_mm is None:
        reasons.append(HOLE_BINDING_PLATE_MISSING)
        length = width = None
    else:
        length = _number(plate_along_length_mm, "plate_along_length_mm")
        width = _number(plate_along_width_mm, "plate_along_width_mm")
        if (abs(binding.plate_along_length_mm - length) > _TOLERANCE_MM
                or abs(binding.plate_along_width_mm - width) > _TOLERANCE_MM):
            reasons.append(HOLE_BINDING_PLATE_MISMATCH)

    if isinstance(feature_quantity, bool) or not isinstance(feature_quantity, (int, float)) \
            or float(feature_quantity) != binding.quantity:
        reasons.append(HOLE_BINDING_QUANTITY_MISMATCH)
    try:
        feature_diameter = _number(feature_diameter_mm, "feature_diameter_mm")
    except ValueError:
        reasons.append(HOLE_BINDING_DIAMETER_MISMATCH)
    else:
        if abs(feature_diameter - binding.diameter_mm) > _TOLERANCE_MM:
            reasons.append(HOLE_BINDING_DIAMETER_MISMATCH)
    try:
        reviewed_centres = _centres(feature_centres)
    except ValueError:
        reasons.append(HOLE_BINDING_CENTRES_MISMATCH)
    else:
        if not _same_centres(reviewed_centres, binding.centres):
            reasons.append(HOLE_BINDING_CENTRES_MISMATCH)

    if length is not None and width is not None:
        placement = resolve_hole_placement(
            PlateHoleDetail(
                quantity=binding.quantity,
                diameter_mm=binding.diameter_mm,
                chain_along_length_mm=binding.chain_along_length_mm,
                chain_along_width_mm=binding.chain_along_width_mm,
                source_drawing=binding.drawing_id,
                source_page=binding.page_number,
                datum_origin=binding.datum_origin,
            ),
            plate_along_length_mm=length,
            plate_along_width_mm=width,
        )
        if not placement.resolved or not _same_centres(placement.centres, binding.centres):
            reasons.append(HOLE_BINDING_CHAINS_DO_NOT_PLACE_THE_FEATURE)

    return tuple(reasons)
