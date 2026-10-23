"""
MEMBER READINESS PREFLIGHT — why a source-derived member is, or is not, eligible
for geometry.

WHAT THIS IS. One read-only function over evidence the system ALREADY holds — a member
entry as an extraction recorded it, and a section matcher — that answers, per member:
what did the source state, what does the catalogue answer, what did the existing
eligibility checks decide, and therefore WHAT MUST BE DECIDED NEXT. It is written for one
real connection (Selby VIEW B-B: `005`, `PL018`, `PL032`, `PL025`) and is general over any
member entry of the same shape.

IT DECIDES NOTHING AND CHANGES NOTHING. Nothing here resolves a section, admits a member,
builds geometry, writes a row or reaches the network on its own. Every judgement it
reports is one an existing authority already made:

  - the catalogue answer comes from `validation.rules.match_member_section` and the
    identity rule from `validation.rules.validate_extraction` — the same two the
    production pipeline uses, so the preflight cannot disagree with it;
  - eligibility comes from `cad_engine.real_member_adapter`, the one authority on whether
    a member may reach CAD, and the preflight calls it rather than restating its rules;
  - "would it build" comes from actually attempting `cad_engine.interface.generate_geometry`
    on the member the adapter returned, so a member is never reported buildable on a
    promise. The attempt is in-process and read-only.

THE REMEDY VOCABULARY, and one deliberate split. Five of the six remedy names describe the
member's own SOURCE DATA, and they are ordered so that the first one that applies is the
one reported. `PLACEMENT_OR_CONNECTION_REVIEW_REQUIRED` is different in kind: it is not a
property of a member's data but of whether an ASSEMBLY can be produced, so it is recorded
in `drawing_blockers` rather than as the remedy. A member whose section, length and
catalogue identity are all settled is therefore reported `EXACT_MATCH_READY` with a
placement blocker, instead of being mislabelled as data-blocked when its data is complete.

THE EXISTING VOCABULARY IS REUSED, NOT DUPLICATED. `resolution` on a finding is exactly
`SectionMatcher`'s own `EXACT` / `SUFFIX_FALLBACK` / `NONE`, and `category` /
`review_status` are exactly `validate_extraction`'s own values. The remedy names sit BESIDE
those, describing the decision rather than restating the condition.

WHAT IT DOES NOT DO, and cannot: it does not make `310UB40` the catalogue's `310UB40.4`,
does not make `160x10PL` a catalogue row, and does not turn a missing length into one. A
member the catalogue cannot answer is reported as unanswerable, with the condition named.
"""

from dataclasses import dataclass
from typing import Any, Mapping, Sequence

from app.cad_engine.errors import GeometryValidationError
from app.cad_engine.plate_joint_readiness import PLATE_JOINT_REVIEW_REQUIRED
from app.cad_engine.interface import generate_geometry
from app.cad_engine.real_member_adapter import real_member_to_validated_member
from app.engineering_data.section_matcher import (
    RESOLUTION_EXACT,
    RESOLUTION_NONE,
    RESOLUTION_SUFFIX_FALLBACK,
)
from app.validation.rules import match_member_section, validate_extraction

__all__ = [
    "REMEDY_EXACT_MATCH_READY", "REMEDY_NAMING_REVIEW_REQUIRED",
    "REMEDY_REFERENCE_DATA_MISSING", "REMEDY_SOURCE_EVIDENCE_MISSING",
    "REMEDY_MEMBER_REVIEW_REQUIRED", "REMEDY_PLACEMENT_OR_CONNECTION_REVIEW_REQUIRED",
    "REMEDIES", "MemberReadinessFinding", "preflight_member", "preflight_members",
]

#: What must be DECIDED about a member's own source data, or that nothing must be.
REMEDY_EXACT_MATCH_READY = "EXACT_MATCH_READY"
REMEDY_NAMING_REVIEW_REQUIRED = "NAMING_REVIEW_REQUIRED"
REMEDY_REFERENCE_DATA_MISSING = "REFERENCE_DATA_MISSING"
REMEDY_SOURCE_EVIDENCE_MISSING = "SOURCE_EVIDENCE_MISSING"
REMEDY_MEMBER_REVIEW_REQUIRED = "MEMBER_REVIEW_REQUIRED"
#: Not a property of a member's data: whether an assembly (and so a drawing) can be
#: produced. Recorded in `drawing_blockers`, never as the remedy — see the module docstring.
REMEDY_PLACEMENT_OR_CONNECTION_REVIEW_REQUIRED = "PLACEMENT_OR_CONNECTION_REVIEW_REQUIRED"

REMEDIES = (
    REMEDY_EXACT_MATCH_READY,
    REMEDY_NAMING_REVIEW_REQUIRED,
    REMEDY_REFERENCE_DATA_MISSING,
    REMEDY_SOURCE_EVIDENCE_MISSING,
    REMEDY_MEMBER_REVIEW_REQUIRED,
    REMEDY_PLACEMENT_OR_CONNECTION_REVIEW_REQUIRED,
)

#: The member-review status the adapter refuses on — named as the pipeline names it.
_REVIEW_REQUIRED = "review_required"


def _positive_number(value: Any) -> bool:
    """A trustworthy length: a real number, not a bool, positive and finite."""
    if value is None or isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    return value > 0 and value == value and value not in (float("inf"), float("-inf"))


@dataclass(frozen=True)
class MemberReadinessFinding:
    """One member's readiness, as plain data.

    `section_token` is the source's own string, VERBATIM. `catalogue_name` is set ONLY for
    an exact catalogue identity — an alternative the matcher found is reported in
    `alternative_name` and is never promoted to identity. `adapter_refusal` and
    `geometry_refusal` are the existing authorities' own messages, verbatim.
    """
    mark: str | None
    section_token: str | None
    length_mm: float | None
    source_page: int | None
    source_drawing: str | None
    analysis_run_id: str | None
    catalogue_name: str | None            # EXACT identity only; None otherwise
    resolution: str | None                # SectionMatcher's own EXACT/SUFFIX_FALLBACK/NONE
    alternative_name: str | None          # what the matcher found, when it was not identity
    category: str | None                  # validate_extraction's own category
    review_status: str | None
    adapter_admitted: bool
    adapter_refusal: str | None
    geometry_built: bool
    geometry_length_mm: float | None
    geometry_refusal: str | None
    remedy: str
    drawing_blockers: tuple[str, ...]
    notes: tuple[str, ...]

    def __post_init__(self) -> None:
        if self.remedy not in REMEDIES:
            raise ValueError(f"remedy must be one of {list(REMEDIES)} (got {self.remedy!r}).")


def preflight_member(member: Mapping[str, Any], matcher: Any, *,
                     page_number: int | None = None,
                     source_drawing: str | None = None,
                     analysis_run_id: str | None = None,
                     placement_evidence: Any = None,
                     joint_readiness: Any = None,
                     plate_joint_required: bool = False) -> MemberReadinessFinding:
    """Why ONE source-derived member is, or is not, eligible for geometry.

    `member` is the entry as the extraction recorded it — the shape the capture carries:
    `{"mark": ..., "section": ..., "length_mm": ..., ...}`. It is READ, never written: a
    copy is handed to the validators so that no call can reach the caller's own object.
    `matcher` is the caller's own `SectionMatcher` (or a double).

    `placement_evidence`, when given, is whatever establishes WHERE this member sits; when
    it is None — which is the state of the whole system today, since no persisted source
    for a placement exists — the member is reported with a placement/connection blocker.
    """
    mark = member.get("mark")
    token = member.get("section")
    length = member.get("length_mm")
    notes: list[str] = []

    # ---- the catalogue answer, through the repository's own matching call ----
    resolution: str | None = None
    catalogue_name: str | None = None
    alternative_name: str | None = None
    category: str | None = None
    review_status: str | None = None
    row: dict[str, Any] | None = None
    if isinstance(token, str) and token.strip():
        # The matcher's OWN alternative, recorded before the identity rule applies to it.
        found_resolution, _token, found_row = match_member_section(matcher, token)
        if found_row is not None and found_row.get("name") != token:
            alternative_name = found_row.get("name")
        # The repository's own validation, on a COPY, which is what decides identity
        # (`section_name`), the category and any review flag. Never re-derived here.
        outcome = validate_extraction([dict(member)], matcher)
        if outcome["members"]:
            row = dict(outcome["members"][0])
            resolution = row.get("section_resolution")
            catalogue_name = row.get("section_name")
            category = row.get("category")
            review_status = row.get("review_status")
        else:
            notes.append(
                "the existing validation did not produce a member row for this entry "
                "(it was excluded rather than persisted); nothing was inferred from that."
            )
        if resolution is None and found_resolution is not None:
            resolution = found_resolution
        if resolution == RESOLUTION_EXACT:
            alternative_name = None          # the exact row IS the match, not an alternative

    # ---- eligibility, from the adapter itself ----
    admitted, refusal, validated = False, None, None
    if row is not None:
        adapter_row = {
            **row,
            "mark": mark,
            "length_mm": length,
            "source_page": page_number,
            "source_drawing_id": source_drawing,
        }
        try:
            validated = real_member_to_validated_member(adapter_row, matcher)
            admitted = True
        except GeometryValidationError as error:
            refusal = str(error)

    # ---- would it BUILD? asked of the engine, never promised ----
    built, geometry_length, geometry_refusal = False, None, None
    if admitted:
        try:
            geometry = generate_geometry(validated)
            built, geometry_length = True, geometry.length_mm
        except GeometryValidationError as error:
            geometry_refusal = str(error)

    # ---- the remedy: the FIRST thing that must be decided about this member's data ----
    if not (isinstance(token, str) and token.strip()):
        remedy = REMEDY_SOURCE_EVIDENCE_MISSING
        notes.append("the source states no section token for this member.")
    elif not _positive_number(length):
        remedy = REMEDY_SOURCE_EVIDENCE_MISSING
        notes.append(
            f"the source states no trustworthy length (length_mm={length!r}); a length is "
            "never supplied or derived here."
        )
    elif review_status == _REVIEW_REQUIRED:
        remedy = REMEDY_MEMBER_REVIEW_REQUIRED
        notes.append("the existing validation flagged this member review_required.")
    elif resolution == RESOLUTION_SUFFIX_FALLBACK:
        remedy = REMEDY_NAMING_REVIEW_REQUIRED
        notes.append(
            f"the catalogue answers this spelling only by substitution "
            f"({token!r} -> {alternative_name!r}), which the CAD authority rule refuses as "
            "identity; whether the drawing means that section is a naming decision."
        )
    elif resolution == RESOLUTION_NONE or catalogue_name is None:
        remedy = REMEDY_REFERENCE_DATA_MISSING
        notes.append(
            f"the catalogue carries no answer for {token!r}. This states the condition "
            "observed, not its cause: it covers both a section the reference data does not "
            "hold and a spelling it holds under another name, and this preflight does not "
            "guess which."
        )
    elif not admitted:
        remedy = REMEDY_MEMBER_REVIEW_REQUIRED
    elif not built:
        remedy = REMEDY_MEMBER_REVIEW_REQUIRED
        notes.append("the adapter admitted this member but the engine did not build it.")
    else:
        remedy = REMEDY_EXACT_MATCH_READY

    blockers: list[str] = []
    if placement_evidence is None:
        blockers.append(REMEDY_PLACEMENT_OR_CONNECTION_REVIEW_REQUIRED)
    # The plate-joint requirement, when the caller has preflighted it (J63J2). Its blockers are
    # carried through verbatim: a plate whose joint is undecided, or whose decision store could
    # not be read, blocks here exactly as a missing placement does — and a RESOLVED joint adds
    # nothing here, because a decided joint still needs a frame and a placement.
    if joint_readiness is not None:
        for blocker in getattr(joint_readiness, "blockers", ()):
            if blocker not in blockers:
                blockers.append(blocker)
    elif plate_joint_required:
        # A caller that says a plate joint is IN SCOPE must preflight it. Saying nothing is not
        # the same as deciding it: an unchecked joint blocks, exactly as an undecided one does.
        # (This is opt-in, so every existing caller keeps the behaviour it had — see J63J2's audit:
        # the gate is enforced only where a caller ASKS for it, and today no assembly-producing
        # path asks.)
        if PLATE_JOINT_REVIEW_REQUIRED not in blockers:
            blockers.append(PLATE_JOINT_REVIEW_REQUIRED)

    return MemberReadinessFinding(
        mark=mark, section_token=token, length_mm=length, source_page=page_number,
        source_drawing=source_drawing, analysis_run_id=analysis_run_id,
        catalogue_name=catalogue_name, resolution=resolution,
        alternative_name=alternative_name, category=category, review_status=review_status,
        adapter_admitted=admitted, adapter_refusal=refusal,
        geometry_built=built, geometry_length_mm=geometry_length,
        geometry_refusal=geometry_refusal,
        remedy=remedy, drawing_blockers=tuple(blockers), notes=tuple(notes),
    )


def preflight_members(members: Sequence[Mapping[str, Any]], matcher: Any, *,
                      source_drawing: str | None = None,
                      analysis_run_id: str | None = None,
                      placement_evidence: Any = None,
                      plate_joint_required: bool = False) -> tuple[MemberReadinessFinding, ...]:
    """`preflight_member` over a sequence, in the order given — the order is the caller's,
    never re-sorted, so a report keeps the order the connection's own members were read in.

    Each entry states its own source page as `source_page` when it has one; an entry
    without one is reported with `source_page=None` rather than being attributed to a page
    it did not come from."""
    return tuple(
        preflight_member(member, matcher,
                         page_number=member.get("source_page"),
                         source_drawing=source_drawing,
                         analysis_run_id=analysis_run_id,
                         placement_evidence=placement_evidence,
                         plate_joint_required=plate_joint_required)
        for member in members
    )
