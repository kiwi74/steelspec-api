"""THE SOURCE ADDRESS A FEATURE CLAIMS TO HAVE BEEN READ FROM — and nothing more.

WHAT THIS IS
============
Several feature contracts compare a reviewed record with the address the pipeline recorded for
the connection it belongs to. The comparisons are NOT the same rule: the located-hole contract
is fail-closed (a missing recorded drawing, page or view is a refusal) and normalises drawing
and view references by collapsing whitespace and case, while the reviewed-weld and source-
material-list contracts are fail-open (a term is compared only when BOTH sides state it) and
compare drawings by trimming only.

This module therefore provides a SHARED VALUE OBJECT and a SHARED PER-TERM COMPARATOR. It
deliberately does NOT provide a single `matches() -> bool`, a single normaliser, or a single
missing-value policy: those would silently weaken one family by lending it another family's
rules. Each caller supplies its own ordered rules, each rule names its own normaliser, its own
missing-recorded policy and the code/term it reports.

WHAT AN ADDRESS MATCH PROVES
============================
It proves that the record a reviewer declared was read from the source location the pipeline
recorded. It proves NOTHING about the feature's values: not a hole diameter or centre, not a
weld type or size, not a joint association, not an attachment position. Those checks stay in
the feature modules. `FeatureEvidence` therefore carries no `verified` or `bound` boolean that
a caller could mistake for value authority.

NAMING NOTE: this module is stdlib-only and exists beside `reviewed_core` (not inside it).
It must never import a feature module, `app.config`, Supabase, CadQuery, OCP or pypdf.
"""
from __future__ import annotations

import dataclasses
from collections.abc import Mapping
from typing import Any

__all__ = [
    "ADDRESS_DOCUMENT_SHA256",
    "ADDRESS_DRAWING_ID",
    "ADDRESS_PAGE_NUMBER",
    "ADDRESS_DETAIL_REFERENCE",
    "ADDRESS_DRAWING_NUMBER",
    "ADDRESS_REVISION",
    "ADDRESS_TERMS",
    "MATCH_SHA",
    "MATCH_NORMALISED",
    "MATCH_EXACT",
    "MATCH_STRIP",
    "MATCH_PLAIN",
    "MATCH_MODES",
    "MISSING_RECORDED_REFUSES",
    "MISSING_RECORDED_SKIPS",
    "FEATURE_HOLE",
    "FEATURE_WELD",
    "FEATURE_ATTACHMENT",
    "FEATURE_BOLT",
    "FEATURE_KINDS",
    "SourceAddress",
    "AddressRule",
    "FeatureEvidence",
    "address_reasons",
]

#: The address terms the pipeline can actually state. A term a caller does not hold is simply
#: absent from its mapping — it is never defaulted or substituted for another term.
ADDRESS_DOCUMENT_SHA256 = "document_sha256"
ADDRESS_DRAWING_ID = "drawing_id"
ADDRESS_PAGE_NUMBER = "page_number"
ADDRESS_DETAIL_REFERENCE = "detail_reference"
ADDRESS_DRAWING_NUMBER = "drawing_number"
ADDRESS_REVISION = "revision"
ADDRESS_TERMS = (
    ADDRESS_DOCUMENT_SHA256,
    ADDRESS_DRAWING_ID,
    ADDRESS_PAGE_NUMBER,
    ADDRESS_DETAIL_REFERENCE,
    ADDRESS_DRAWING_NUMBER,
    ADDRESS_REVISION,
)

#: How a term is compared. Each mode is the rule an EXISTING contract already applies; none is
#: a new policy and none may be substituted for another.
MATCH_SHA = "sha"                 # declared digest vs recorded.strip().lower(); unavailable distinct
MATCH_NORMALISED = "normalised"   # collapse whitespace + casefold on both sides
MATCH_EXACT = "exact"             # same int, bool refused on the recorded side
MATCH_STRIP = "strip"             # str() both sides, trim only
MATCH_PLAIN = "plain"             # bare equality of the two stated values
MATCH_MODES = (MATCH_SHA, MATCH_NORMALISED, MATCH_EXACT, MATCH_STRIP, MATCH_PLAIN)

#: What a rule does when the RECORDED side does not state the term.
MISSING_RECORDED_REFUSES = "refuses"   # fail-closed (hole drawing/page/view)
MISSING_RECORDED_SKIPS = "skips"       # fail-open (weld / material list)

#: The closed feature vocabulary. It selects the ADDRESS schema a caller uses; it never selects
#: or implies a value check. An unknown kind is refused at construction.
FEATURE_HOLE = "hole"
FEATURE_WELD = "weld"
FEATURE_ATTACHMENT = "attachment"
FEATURE_BOLT = "bolt"
#: M7 — a reviewed plate OUTLINE (cut/edge features) read from a named source.
FEATURE_PLATE_OUTLINE = "plate_outline"
FEATURE_KINDS = (
    FEATURE_HOLE, FEATURE_WELD, FEATURE_ATTACHMENT, FEATURE_BOLT, FEATURE_PLATE_OUTLINE)


def _present_text(value: Any) -> str | None:
    """A non-blank string, or None. A present value is returned exactly as given."""
    if isinstance(value, str) and value.strip():
        return value
    return None


def _normalised(value: Any) -> str:
    """Whitespace collapsed and casefolded — the located-hole contract's rule."""
    return " ".join(str(value).split()).casefold()


@dataclasses.dataclass(frozen=True)
class SourceAddress:
    """What one side of a binding says about WHERE a record was read.

    Every term is optional because no single family holds them all: the hole contract has a
    digest, drawing, page and view; the weld contract has a named drawing and page only. A term
    that is `None` is ABSENT. It is never a wildcard, never inferred from another term, and
    never filled from a neighbouring page or record.

    `document_sha256` is a content digest, not a project document id. `drawing_id` is whatever
    drawing identity the containing contract compares — a stable id or the sheet name a reviewer
    stated — and this object does not decide which; the feature module does.
    """
    drawing_id: str | None = None
    page_number: int | None = None
    detail_reference: str | None = None
    document_sha256: str | None = None
    drawing_number: str | None = None
    revision: str | None = None

    def __post_init__(self) -> None:
        if self.drawing_id is not None and not isinstance(self.drawing_id, str):
            raise ValueError(f"drawing_id must be a string or None (got {self.drawing_id!r}).")
        if self.page_number is not None:
            if isinstance(self.page_number, bool) or not isinstance(self.page_number, int) \
                    or self.page_number < 1:
                raise ValueError(
                    f"page_number must be a positive whole number or None "
                    f"(got {self.page_number!r}).")
        for name in ("detail_reference", "document_sha256", "drawing_number", "revision"):
            value = getattr(self, name)
            if value is not None and not isinstance(value, str):
                raise ValueError(f"{name} must be a string or None (got {value!r}).")

    def as_mapping(self) -> dict[str, Any]:
        """The stated terms only. An absent term is omitted, never mapped to None-as-wildcard."""
        return {
            name: value for name in ADDRESS_TERMS
            if (value := getattr(self, name)) is not None
        }


@dataclasses.dataclass(frozen=True)
class AddressRule:
    """One term's comparison policy and the string a caller wants back when it fails.

    `reported` is what `address_reasons` returns for this term — a refusal code, or a term name
    the caller formats into its own message. `unavailable` is returned instead when the RECORDED
    side does not state the value at all (only meaningful for `MATCH_SHA`, which distinguishes
    "cannot prove" from "proven different").
    """
    term: str
    reported: str
    mode: str
    missing_recorded: str = MISSING_RECORDED_REFUSES
    unavailable: str | None = None

    def __post_init__(self) -> None:
        if self.term not in ADDRESS_TERMS:
            raise ValueError(f"term must be one of {list(ADDRESS_TERMS)} (got {self.term!r}).")
        if self.mode not in MATCH_MODES:
            raise ValueError(f"mode must be one of {list(MATCH_MODES)} (got {self.mode!r}).")
        if self.missing_recorded not in (MISSING_RECORDED_REFUSES, MISSING_RECORDED_SKIPS):
            raise ValueError(
                f"missing_recorded must be {MISSING_RECORDED_REFUSES!r} or "
                f"{MISSING_RECORDED_SKIPS!r} (got {self.missing_recorded!r}).")
        if not isinstance(self.reported, str) or not self.reported:
            raise ValueError("reported must be a non-empty string.")


def _one_rule(rule: AddressRule, declared: Mapping[str, Any],
              recorded: Mapping[str, Any]) -> str | None:
    """The rule's report string when this term fails, or None when it passes or is skipped."""
    value = declared.get(rule.term)
    stated = recorded.get(rule.term)

    if rule.mode == MATCH_SHA:
        if not isinstance(stated, str) or not stated.strip():
            # A caller that cannot hold a server hash (a display-only record) may SKIP the
            # term; every value-bearing contract here REFUSES instead.
            if rule.missing_recorded == MISSING_RECORDED_SKIPS:
                return None
            return rule.unavailable or rule.reported
        if value is None:
            # The declared side did not state a digest; there is nothing to compare.
            return None if rule.missing_recorded == MISSING_RECORDED_SKIPS else rule.reported
        if str(value) != stated.strip().lower():
            return rule.reported
        return None

    if rule.mode == MATCH_EXACT:
        if isinstance(stated, bool) or not isinstance(stated, int):
            return rule.reported if rule.missing_recorded == MISSING_RECORDED_REFUSES else None
        return None if value == stated else rule.reported

    if rule.mode == MATCH_NORMALISED:
        if not isinstance(stated, str) or not stated.strip():
            return rule.reported if rule.missing_recorded == MISSING_RECORDED_REFUSES else None
        if value is None:
            # A required term whose declared side is absent cannot bind; an optional term the
            # caller did not declare is simply not compared.
            return rule.reported if rule.missing_recorded == MISSING_RECORDED_REFUSES else None
        return None if _normalised(value) == _normalised(stated) else rule.reported

    if rule.mode == MATCH_STRIP:
        if rule.missing_recorded == MISSING_RECORDED_SKIPS \
                and (value is None or stated is None):
            return None
        if value is None or stated is None:
            return rule.reported
        return None if str(value).strip() == str(stated).strip() else rule.reported

    if rule.mode == MATCH_PLAIN:
        if rule.missing_recorded == MISSING_RECORDED_SKIPS \
                and (value is None or stated is None):
            return None
        if value is None or stated is None:
            return rule.reported
        return None if value == stated else rule.reported

    raise ValueError(f"unknown match mode {rule.mode!r}.")


def address_reasons(
    declared: SourceAddress | Mapping[str, Any],
    recorded: SourceAddress | Mapping[str, Any],
    rules: tuple[AddressRule, ...],
) -> tuple[str, ...]:
    """Every report string the ordered rules produce, or `()` when the address binds.

    Total and ordered: each rule is evaluated, at most one report is produced per term, and
    nothing short-circuits. `()` means every REQUIRED term matched — it never means the
    feature's values are correct.
    """
    declared_map = declared.as_mapping() if isinstance(declared, SourceAddress) else declared
    recorded_map = recorded.as_mapping() if isinstance(recorded, SourceAddress) else recorded
    if not isinstance(declared_map, Mapping) or not isinstance(recorded_map, Mapping):
        raise TypeError("declared and recorded must be SourceAddress values or mappings.")
    reasons: list[str] = []
    for rule in rules:
        report = _one_rule(rule, declared_map, recorded_map)
        if report is not None:
            reasons.append(report)
    return tuple(reasons)


@dataclasses.dataclass(frozen=True)
class FeatureEvidence:
    """A feature's declared source location, tagged with the feature kind it belongs to.

    This is the SOURCE-SIDE half of a binding and nothing else. It carries no value, no verdict
    and no `verified` flag: an address match establishes which recorded source the feature
    belongs to, while whether its diameter, centres, weld attributes or position are supported
    remains the feature module's own check.
    """
    feature_kind: str
    source_address: SourceAddress

    def __post_init__(self) -> None:
        if self.feature_kind not in FEATURE_KINDS:
            raise ValueError(
                f"feature_kind must be one of {list(FEATURE_KINDS)} "
                f"(got {self.feature_kind!r}); an unknown kind is refused, never defaulted.")
        if not isinstance(self.source_address, SourceAddress):
            raise TypeError(
                "source_address must be a SourceAddress "
                f"(got {type(self.source_address).__name__}).")
