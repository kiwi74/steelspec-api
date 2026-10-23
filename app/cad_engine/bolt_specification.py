"""A BOLT CALL-OUT AS THE SOURCE PRINTS IT — never a manufactured fastener.

WHY THIS EXISTS
===============
The engine captures `bolts[] {quantity, size, grade}`, but that record is an AI observation and
`size` is a free string that frequently holds a HOLE call-out (`"22mm holes"`), a bare number
(`"22"`), or a nominal designation (`"M20"`). No reviewed bolt record exists, so nothing can
carry a source-stated call-out into an output with its provenance and its limits intact.

This module records exactly what an explicit source call-out states, and nothing more:

    "4 - M20 8.8/S BOLTS"   -> quantity 4, nominal designation M20, grade token "8.8/S"
    "2-M16 8.8/S BOLTS"     -> quantity 2, nominal designation M16, grade token "8.8/S"

The grade token is carried VERBATIM and is NOT interpreted: this module does not know whether
`/S` is a grade suffix, a standard, a class or a finish, and it never claims to. The nominal
size is a designation, not a manufactured diameter.

WHAT THIS RECORD IS NOT
=======================
It is NOT physical hardware geometry. It never reaches `physical_bolts`, the generated bolt
solids, the `BOLTS: n × Ød SHAFT` hardware line, or the reviewed `holes` field (whose key is
unhelpfully named `bolts` in the connection record). A bolt call-out and a plate hole are
different facts: a 22 mm hole is not an M22 bolt, and a nominal M20 does not fix a hole size.

Fields the corpus does NOT support are listed in `NOT_ASSERTED` and have no field here:
length, standard, thread, finish, actual diameter, nuts, washers, anchors, the meaning of the
grade token, and whether hardware is supplied. `NOT_ASSERTED` is a statement of absence, never
a default value.

An address match (M2) proves only WHERE the reviewer says they read the call-out. It never
proves the quantity, designation or grade are correct.
"""
from __future__ import annotations

import dataclasses
import re

from app.cad_engine.reviewed_core import (
    PROVENANCE_HUMAN_REVIEWED,
    PROVENANCE_HUMAN_SUPPLEMENTED,
)
from app.cad_engine.source_address import (
    ADDRESS_DETAIL_REFERENCE,
    ADDRESS_DOCUMENT_SHA256,
    ADDRESS_DRAWING_ID,
    ADDRESS_DRAWING_NUMBER,
    ADDRESS_PAGE_NUMBER,
    ADDRESS_REVISION,
    FEATURE_BOLT,
    MATCH_EXACT,
    MATCH_NORMALISED,
    MATCH_SHA,
    MISSING_RECORDED_SKIPS,
    AddressRule,
    FeatureEvidence,
    SourceAddress,
    address_reasons,
)

__all__ = [
    "BOLT_BINDING_DRAWING_MISMATCH",
    "BOLT_BINDING_PAGE_MISMATCH",
    "BOLT_BINDING_DETAIL_MISMATCH",
    "BOLT_BINDING_DRAWING_NUMBER_MISMATCH",
    "BOLT_BINDING_REVISION_MISMATCH",
    "BOLT_BINDING_SOURCE_SHA_MISMATCH",
    "BOLT_BINDING_SOURCE_SHA_UNAVAILABLE",
    "BOLT_BINDING_MALFORMED",
    "BOLT_BINDING_REASONS",
    "BOLT_NOT_ASSERTED",
    "BoltCalloutBindingRefused",
    "BoltSpecification",
    "parse_bolt_callout",
    "validate_bolt_specification",
    "bolt_binding_reasons",
]

BOLT_BINDING_DRAWING_MISMATCH = "BOLT_BINDING_DRAWING_MISMATCH"
BOLT_BINDING_PAGE_MISMATCH = "BOLT_BINDING_PAGE_MISMATCH"
BOLT_BINDING_DETAIL_MISMATCH = "BOLT_BINDING_DETAIL_MISMATCH"
BOLT_BINDING_DRAWING_NUMBER_MISMATCH = "BOLT_BINDING_DRAWING_NUMBER_MISMATCH"
BOLT_BINDING_REVISION_MISMATCH = "BOLT_BINDING_REVISION_MISMATCH"
BOLT_BINDING_SOURCE_SHA_MISMATCH = "BOLT_BINDING_SOURCE_SHA_MISMATCH"
BOLT_BINDING_SOURCE_SHA_UNAVAILABLE = "BOLT_BINDING_SOURCE_SHA_UNAVAILABLE"
#: A reviewed call-out record that is not a `BoltSpecification`, or one that fails its own
#: shape/sanity validation. Never a binding-term mismatch; it is refused before any term is
#: compared.
BOLT_BINDING_MALFORMED = "BOLT_BINDING_MALFORMED"
BOLT_BINDING_REASONS = (
    BOLT_BINDING_DRAWING_MISMATCH,
    BOLT_BINDING_PAGE_MISMATCH,
    BOLT_BINDING_DETAIL_MISMATCH,
    BOLT_BINDING_DRAWING_NUMBER_MISMATCH,
    BOLT_BINDING_REVISION_MISMATCH,
    BOLT_BINDING_SOURCE_SHA_MISMATCH,
    BOLT_BINDING_SOURCE_SHA_UNAVAILABLE,
    BOLT_BINDING_MALFORMED,
)

#: Everything a fastener schedule normally states that this corpus does NOT establish.
BOLT_NOT_ASSERTED = (
    "length",
    "standard",
    "thread",
    "finish",
    "actual_diameter",
    "nuts",
    "washers",
    "anchors",
    "grade_token_meaning",
    "hardware_supplied",
)

_NOMINAL = re.compile(r"^M\d{1,2}$")
#: Words that appear where a grade token would sit but are NOT grades.
_NON_GRADE_TOKENS = frozenset({"CHE", "CHEMSET", "CONT", "CONTINUOUS", "COACH",
                              "SCREWS", "ANCHORS", "WASHERS"})
#: `<quantity> - <Mnn> [<grade token>] BOLTS`. The call-out must state BOLTS; a bare
#: designation, a hole call-out or an anchor/chemset phrase is refused rather than guessed at.
_CALLOUT = re.compile(
    r"^(?P<quantity>\d+)\s*-\s*(?P<size>M\d{1,2})"
    r"(?:\s+(?P<grade>[A-Za-z0-9][A-Za-z0-9./]*))?\s+BOLTS$",
    re.IGNORECASE)


@dataclasses.dataclass(frozen=True)
class BoltSpecification:
    """One explicit source bolt call-out, with its address and its stated limits.

    `grade_token` is VERBATIM and uninterpreted (e.g. `"8.8/S"`). `nominal_size` is a
    designation (`"M20"`), not a diameter. There is deliberately no length, standard, thread,
    finish, nut, washer, anchor or actual-diameter field.
    """
    source_callout: str
    quantity: int
    nominal_size: str
    source_address: SourceAddress
    provenance: str = PROVENANCE_HUMAN_REVIEWED
    grade_token: str | None = None

    @property
    def not_asserted(self) -> tuple[str, ...]:
        """The fields this record does NOT establish — always the full documented set."""
        return BOLT_NOT_ASSERTED

    def address_evidence(self) -> FeatureEvidence:
        return _address_evidence(self)


class BoltCalloutBindingRefused(ValueError):
    """A reviewed bolt call-out that does not bind to its recorded source.

    Carries the named `reasons` (`BOLT_BINDING_REASONS`) so a caller can report WHICH term
    failed — drawing, page, detail, drawing number, revision or document hash — rather than a
    single opaque string. It says nothing about the call-out's own quantity, designation or
    grade; those are the reviewer's reading, checked only against the literal call-out.
    """

    def __init__(self, reasons, detail: str = "") -> None:
        self.reasons = tuple(reasons)
        message = ("the reviewed bolt call-out does not bind to the recorded source: "
                   + ", ".join(self.reasons))
        if detail:
            message = f"{message} ({detail})"
        super().__init__(message)


def _address_evidence(spec: "BoltSpecification") -> FeatureEvidence:
    """The declared source address, tagged as a bolt feature — no value, no verdict."""
    return FeatureEvidence(feature_kind=FEATURE_BOLT, source_address=spec.source_address)


def _text(value: object) -> str | None:
    if isinstance(value, str) and value.strip():
        return " ".join(value.split())
    return None


def parse_bolt_callout(
    callout: str, *, source_address: SourceAddress, provenance: str = PROVENANCE_HUMAN_REVIEWED,
) -> BoltSpecification:
    """Parse ONE explicit source bolt call-out, or raise ValueError stating why not.

    A hole call-out (`22mm holes`), a bare number (`22`), a lone designation (`M20`), an
    anchor/chemset phrase, or a call-out with no stated BOLTS noun is REFUSED — never repaired
    into a specification.
    """
    text = " ".join(str(callout).split())
    match = _CALLOUT.match(text)
    if match is None:
        raise ValueError(
            f"the call-out {text!r} is not an explicit `<quantity> - <Mnn> [grade] BOLTS` "
            "statement; a nominal alone, a hole call-out, a bare number or an anchor phrase "
            "is not a bolt specification.")
    spec = BoltSpecification(
        source_callout=text,
        quantity=int(match.group("quantity")),
        nominal_size=match.group("size").upper(),
        source_address=source_address,
        provenance=provenance,
        grade_token=_text(match.group("grade")),
    )
    validate_bolt_specification(spec)
    return spec


def validate_bolt_specification(spec: BoltSpecification) -> None:
    """Refuse a bolt specification that does not hold together. Raises ValueError.

    This is a SHAPE/RANGE check only. It does not verify the values against the drawing: an
    address match never proves quantity, designation or grade.
    """
    if not isinstance(spec, BoltSpecification):
        raise TypeError(f"spec must be a BoltSpecification (got {type(spec).__name__}).")
    # THE LITERAL AND THE FIELDS MUST AGREE. A directly-constructed record cannot state one
    # call-out and carry different values: the call-out is re-parsed and compared.
    match = _CALLOUT.match(_text(spec.source_callout) or "")
    if match is None:
        raise ValueError(
            f"source_callout {spec.source_callout!r} is not an explicit "
            "`<quantity> - <Mnn> [grade] BOLTS` statement.")
    if int(match.group("quantity")) != spec.quantity \
            or match.group("size").upper() != spec.nominal_size \
            or _text(match.group("grade")) != spec.grade_token:
        raise ValueError(
            "source_callout does not state the recorded quantity, nominal designation and "
            "grade token; the literal and its interpretation are never allowed to disagree.")
    if _text(spec.source_callout) is None:
        raise ValueError("source_callout must be the non-blank call-out as the source prints it.")
    if isinstance(spec.quantity, bool) or not isinstance(spec.quantity, int) or spec.quantity < 1:
        raise ValueError(f"quantity must be a positive whole number (got {spec.quantity!r}).")
    if not isinstance(spec.nominal_size, str) or not _NOMINAL.match(spec.nominal_size):
        raise ValueError(
            f"nominal_size must be a nominal M-designation such as 'M20' "
            f"(got {spec.nominal_size!r}); a diameter is never used here.")
    if spec.grade_token is not None and (_text(spec.grade_token) is None
                                         or _text(spec.grade_token) != spec.grade_token):
        raise ValueError(
            f"grade_token must be the verbatim non-blank token or None "
            f"(got {spec.grade_token!r}).")
    if spec.grade_token is not None \
            and spec.grade_token.upper().strip(".") in _NON_GRADE_TOKENS:
        raise ValueError(
            f"{spec.grade_token!r} is a fastener/continuity word, not a grade token; it is "
            "never recorded as one.")
    if not isinstance(spec.source_address, SourceAddress):
        raise TypeError("source_address must be a SourceAddress.")
    if spec.provenance not in (PROVENANCE_HUMAN_REVIEWED, PROVENANCE_HUMAN_SUPPLEMENTED):
        raise ValueError(
            f"provenance must be {PROVENANCE_HUMAN_REVIEWED!r} or "
            f"{PROVENANCE_HUMAN_SUPPLEMENTED!r} (got {spec.provenance!r}); an AI observation "
            "never authorizes a bolt specification.")


#: A bolt claim is a LOCATED claim, so its recorded drawing/page/detail are FAIL-CLOSED,
#: exactly as the located-hole contract's are. The SHA and the optional number/revision are
#: compared when both sides state them; a caller that cannot hold a server hash skips it
#: rather than inventing one, and the report says so.
_BINDING_RULES = (
    AddressRule(ADDRESS_DOCUMENT_SHA256, BOLT_BINDING_SOURCE_SHA_MISMATCH, MATCH_SHA,
                MISSING_RECORDED_SKIPS),
    AddressRule(ADDRESS_DRAWING_ID, BOLT_BINDING_DRAWING_MISMATCH, MATCH_NORMALISED),
    AddressRule(ADDRESS_PAGE_NUMBER, BOLT_BINDING_PAGE_MISMATCH, MATCH_EXACT),
    AddressRule(ADDRESS_DETAIL_REFERENCE, BOLT_BINDING_DETAIL_MISMATCH, MATCH_NORMALISED),
    AddressRule(ADDRESS_DRAWING_NUMBER, BOLT_BINDING_DRAWING_NUMBER_MISMATCH,
                MATCH_NORMALISED, MISSING_RECORDED_SKIPS),
    AddressRule(ADDRESS_REVISION, BOLT_BINDING_REVISION_MISMATCH,
                MATCH_NORMALISED, MISSING_RECORDED_SKIPS),
)


def bolt_binding_reasons(
    spec: BoltSpecification,
    *,
    recorded_drawing_id: object,
    recorded_page: object,
    recorded_detail_reference: object,
    recorded_drawing_number: object = None,
    recorded_revision: object = None,
    server_document_sha256: object = None,
) -> tuple[str, ...]:
    """Why this bolt specification does not bind to the recorded source, or `()`.

    A missing recorded drawing, page or view is refused exactly as a conflicting one is. `()`
    means the ADDRESS matched; it says nothing about the call-out's quantity, designation or
    grade.
    """
    if not isinstance(spec, BoltSpecification):
        raise TypeError(f"spec must be a BoltSpecification (got {type(spec).__name__}).")
    # A DECLARED digest that the server cannot corroborate is a refusal, not a skip: only a
    # caller that states no digest at all may skip the term.
    reasons: list[str] = []
    if spec.source_address.document_sha256 is not None \
            and (not isinstance(server_document_sha256, str)
                 or not server_document_sha256.strip()):
        reasons.append(BOLT_BINDING_SOURCE_SHA_UNAVAILABLE)
    return tuple(reasons) + address_reasons(
        {
            ADDRESS_DOCUMENT_SHA256: spec.source_address.document_sha256,
            ADDRESS_DRAWING_ID: spec.source_address.drawing_id,
            ADDRESS_PAGE_NUMBER: spec.source_address.page_number,
            ADDRESS_DETAIL_REFERENCE: spec.source_address.detail_reference,
            ADDRESS_DRAWING_NUMBER: spec.source_address.drawing_number,
            ADDRESS_REVISION: spec.source_address.revision,
        },
        {
            ADDRESS_DOCUMENT_SHA256: server_document_sha256,
            ADDRESS_DRAWING_ID: recorded_drawing_id,
            ADDRESS_PAGE_NUMBER: recorded_page,
            ADDRESS_DETAIL_REFERENCE: recorded_detail_reference,
            ADDRESS_DRAWING_NUMBER: recorded_drawing_number,
            ADDRESS_REVISION: recorded_revision,
        },
        _BINDING_RULES,
    )
