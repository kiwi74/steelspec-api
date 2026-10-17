"""THE PRODUCTION PILOT SHOP-DRAWING PACKAGE — recorded evidence, not fixtures.

WHAT THIS IS
============
One read-only production composition that turns a project's RECORDED evidence into
the pilot package a fabricator can review:

    recorded page captures + recorded decisions
        -> assembly_schedule_for_project()          (the existing boundary)
        -> one assembly-schedule PDF                (the existing renderer)
        -> trustworthy single-part member sheets    (the existing renderer)
        -> one deterministic manifest + ZIP

It is deliberately the SAME output shape the offline A006 pilot proved: a schedule,
one single-part sheet per member the evidence supports, and a manifest naming every
blocked member and every missing capability. It is NOT the offline fixture builder:
nothing here supplies a fixture grade, a fixture weld note, a fixture source weight
or a fixture decision. Every input is read from the project the caller named.

WHAT IT NEVER DOES
==================
  * It never infers a member identity, an assembly membership, a section, a length,
    a quantity, a grade, a weld note or a source weight.
  * It never uses a catalogue unit weight as a source line weight. The schedule's
    source-weight column stays `NOT STATED`; catalogue weights appear only inside a
    member sheet's own shop material list, labelled as kg/m from the catalogue.
  * It never draws a member sheet for a row that is unplaced, conflicted, incomplete,
    review-required, in a spelling collision, unsupported by an EXACT catalogue
    match, or has no source page.
  * It never generates connection drawings, placeholder geometry or a READY claim.
  * It never writes a database row, a revision, a claim, a pointer or a storage
    object. The package is returned to the caller as bytes.

PAGINATION
==========
The schedule renderer pages its output. Every page carries the pilot masthead, the
schedule header is repeated after a page break, and no row is silently dropped.
"""
from __future__ import annotations

import dataclasses
import datetime
import hashlib
import json
import re
import tempfile
import zipfile
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

import reportlab.rl_config as _rl_config

from app.cad_engine.assembly import PlacedMember
from app.cad_engine.assembly_schedule import (
    ASSEMBLY_SCHEDULE_COMPLETE,
    AssemblySchedule,
    AssemblyScheduleRow,
)
from app.cad_engine.interface import generate_geometry
from app.cad_engine.placement import MemberPlacement, place_member_geometry
from app.cad_engine.real_member_adapter import real_member_to_validated_member
from app.drawing_generator.assembly_schedule_sheet import build_assembly_schedule_pdf
from app.drawing_generator.interface import generate_placed_member_fabrication_drawing_pdf
from app.production_assembly_schedule import (
    assembly_schedule_for_project,
    recorded_documents_for_project,
)

__all__ = [
    "PACKAGE_SCHEMA",
    "PACKAGE_STATUS_PILOT",
    "PACKAGE_STATUS_INCOMPLETE",
    "PACKAGE_STATUSES",
    "PACKAGE_SCOPE_STATEMENT",
    "PILOT_REVIEW_MARKING",
    "MAX_ASSEMBLY_REFERENCE_LENGTH",
    "MAX_MEMBER_SHEETS",
    "SHOP_DRAWING_PACKAGE_ASSEMBLY_REQUIRED",
    "SHOP_DRAWING_PACKAGE_ASSEMBLY_INVALID",
    "SHOP_DRAWING_PACKAGE_ASSEMBLY_TOO_LONG",
    "SHOP_DRAWING_PACKAGE_DATE_REQUIRED",
    "SHOP_DRAWING_PACKAGE_MEMBER_LIMIT_EXCEEDED",
    "SHOP_DRAWING_PACKAGE_PROJECT_REQUIRED",
    "SHOP_DRAWING_PACKAGE_MATCHER_REQUIRED",
    "validate_assembly_reference",
    "ShopDrawingPackageRefused",
    "PackageArtifact",
    "PackageBlockedItem",
    "ShopDrawingPackage",
    "build_shop_drawing_package",
    "default_repository",
    "default_section_matcher",
    "default_decisions_for_project",
]

PACKAGE_SCHEMA = "steelspec-production-shop-drawing-package-1"

#: `READY` is deliberately absent. This module cannot return a fabrication-readiness
#: status, and no caller may mistake a pilot review package for one.
PACKAGE_STATUS_PILOT = "PILOT"
PACKAGE_STATUS_INCOMPLETE = "INCOMPLETE"
PACKAGE_STATUSES = (PACKAGE_STATUS_PILOT, PACKAGE_STATUS_INCOMPLETE)

PILOT_REVIEW_MARKING = "PILOT REVIEW — NOT FOR CONSTRUCTION"

#: The package date is REQUIRED from the caller. There is no fixture or "today" fallback:
#: a title block must never imply a drawing issue date that the project did not record.
PACKAGE_SCOPE_STATEMENT = (
    "PILOT REVIEW PACKAGE — NOT FOR CONSTRUCTION. It contains an assembly schedule, "
    "source-cited single-part member sheets and an explicit register of every blocked "
    "member and capability. No engineering or dimensional verification was performed; "
    "7AG identity/integrity checks and 7AQ/7AR acceptance/packaging are not applied. "
    "THIS IS NOT A FABRICATION-READY PACKAGE."
)

SHOP_DRAWING_PACKAGE_ASSEMBLY_REQUIRED = "SHOP_DRAWING_PACKAGE_ASSEMBLY_REQUIRED"
SHOP_DRAWING_PACKAGE_ASSEMBLY_INVALID = "SHOP_DRAWING_PACKAGE_ASSEMBLY_INVALID"
SHOP_DRAWING_PACKAGE_ASSEMBLY_TOO_LONG = "SHOP_DRAWING_PACKAGE_ASSEMBLY_TOO_LONG"
SHOP_DRAWING_PACKAGE_DATE_REQUIRED = "SHOP_DRAWING_PACKAGE_DATE_REQUIRED"
SHOP_DRAWING_PACKAGE_MEMBER_LIMIT_EXCEEDED = (
    "SHOP_DRAWING_PACKAGE_MEMBER_LIMIT_EXCEEDED"
)
SHOP_DRAWING_PACKAGE_PROJECT_REQUIRED = "SHOP_DRAWING_PACKAGE_PROJECT_REQUIRED"
SHOP_DRAWING_PACKAGE_MATCHER_REQUIRED = "SHOP_DRAWING_PACKAGE_MATCHER_REQUIRED"

#: One synchronous HTTP request renders every eligible member sheet. This bound keeps the
#: request finite and predictable; A006 (five members) is far below it. It is a workload
#: bound, not an engineering limit or a completeness claim.
MAX_MEMBER_SHEETS = 40

#: The assembly identifier is caller input and becomes part of filenames. It is admitted
#: only as a simple printed 1-64 character mark: letters/digits first, then letters,
#: digits, spaces, dot, underscore, hash or hyphen. Path separators, control characters,
#: quotes and other punctuation are refused before any read or file is written.
MAX_ASSEMBLY_REFERENCE_LENGTH = 64
ASSEMBLY_REFERENCE_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 ._#-]*$")

# --- Blocked-item codes. Every one is a statement about what was NOT produced. --------
MEMBER_SHEET_BLOCKED = "MEMBER_SHEET_BLOCKED"
MEMBER_ROW_UNPLACED = "MEMBER_ROW_UNPLACED"
MEMBER_ROW_CONFLICTED = "MEMBER_ROW_CONFLICTED"
MEMBER_ROW_INCOMPLETE = "MEMBER_ROW_INCOMPLETE"
MEMBER_ROW_SPELLING_COLLISION = "MEMBER_ROW_SPELLING_COLLISION"
MEMBER_ROW_REVIEW_REQUIRED = "MEMBER_ROW_REVIEW_REQUIRED"
MEMBER_ROW_NOT_PERSISTED = "MEMBER_ROW_NOT_PERSISTED"
MEMBER_ROWS_UNAVAILABLE = "MEMBER_ROWS_UNAVAILABLE"
MEMBER_SHEET_SOURCE_NOT_RECORDED = "MEMBER_SHEET_SOURCE_NOT_RECORDED"
CATALOGUE_SECTION_MISSING = "CATALOGUE_SECTION_MISSING"
CATALOGUE_SECTION_NOT_EXACT = "CATALOGUE_SECTION_NOT_EXACT"
SCHEDULE_NOT_COMPLETE = "SCHEDULE_NOT_COMPLETE"
SCHEDULE_EMPTY = "SCHEDULE_EMPTY"
GRADE_NOT_STATED = "GRADE_NOT_STATED"
SOURCE_LINE_WEIGHT_NOT_RECORDED = "SOURCE_LINE_WEIGHT_NOT_RECORDED"
WELD_NOTE_NOT_RECORDED = "WELD_NOTE_NOT_RECORDED"
CONNECTION_DRAWINGS_NOT_INCLUDED = "CONNECTION_DRAWINGS_NOT_INCLUDED"
ENGINEERING_VERIFICATION_NOT_PERFORMED = "ENGINEERING_VERIFICATION_NOT_PERFORMED"
FABRICATION_READY_NOT_CLAIMED = "FABRICATION_READY_NOT_CLAIMED"

# The resolution vocabulary, written here rather than imported so this module does not
# pull `app.supabase_client` (and its import-time configuration) into every importer.
# A test pins these three strings equal to `app.engineering_data.section_matcher`'s.
RESOLUTION_EXACT = "EXACT"
RESOLUTION_SUFFIX_FALLBACK = "SUFFIX_FALLBACK"
RESOLUTION_NONE = "NONE"

SOURCE_NOT_RECORDED = "SOURCE NOT RECORDED"
_SAFE = re.compile(r"[^A-Za-z0-9._-]+")


class ShopDrawingPackageRefused(ValueError):
    """A request the package builder will not turn into files, named by its own code."""

    def __init__(self, code: str, statement: str) -> None:
        super().__init__(statement)
        self.code = code
        self.statement = statement


def validate_assembly_reference(value: object) -> str:
    """The assembly mark as admitted input, or a named refusal.

    Validation happens BEFORE evidence is read and BEFORE any filename is constructed.
    A blank mark is the required refusal; an unsafe or overlong mark is refused rather
    than sanitized into an identifier the caller did not state.
    """
    if not isinstance(value, str) or not value.strip():
        raise ShopDrawingPackageRefused(
            SHOP_DRAWING_PACKAGE_ASSEMBLY_REQUIRED,
            "the package requires the assembly mark it is for; the assembly is never "
            "inferred from a page, a filename, a member mark or a section.",
        )
    mark = value.strip()
    if len(mark) > MAX_ASSEMBLY_REFERENCE_LENGTH:
        raise ShopDrawingPackageRefused(
            SHOP_DRAWING_PACKAGE_ASSEMBLY_TOO_LONG,
            f"the assembly mark is {len(mark)} characters; the maximum is "
            f"{MAX_ASSEMBLY_REFERENCE_LENGTH}. No package was generated.",
        )
    if not ASSEMBLY_REFERENCE_PATTERN.fullmatch(mark):
        raise ShopDrawingPackageRefused(
            SHOP_DRAWING_PACKAGE_ASSEMBLY_INVALID,
            "the assembly mark must be a simple printed identifier (letters, digits, "
            "spaces, dot, underscore, hash or hyphen); path separators, control "
            "characters and other punctuation are refused. No package was generated.",
        )
    return mark


@dataclasses.dataclass(frozen=True)
class PackageArtifact:
    filename: str
    sha256: str
    artifact_kind: str
    mark: str | None = None


@dataclasses.dataclass(frozen=True)
class PackageBlockedItem:
    code: str
    detail: str
    mark: str | None = None


@dataclasses.dataclass(frozen=True)
class ShopDrawingPackage:
    status: str
    schedule_state: str
    project_id: str
    project_id_label: str
    assembly_reference: str
    artifacts: tuple[PackageArtifact, ...]
    blocked_items: tuple[PackageBlockedItem, ...]
    manifest: Mapping[str, Any]
    manifest_bytes: bytes
    zip_bytes: bytes
    zip_filename: str
    output_dir: Path


# ======================================================================================
# The production seams. Imported on USE, so importing this module needs no configuration
# and no database client. Tests replace these three functions.
# ======================================================================================
def default_repository():
    """The project store the package reads. Imported on use, never at import time."""
    from app.engineering_data import repository

    return repository


def default_section_matcher():
    """The production section matcher. Constructing it performs the catalogue read."""
    from app.engineering_data.section_matcher import SectionMatcher

    return SectionMatcher()


def default_decisions_for_project(project_id: str):
    """The decisions the schedule boundary should load, or None to let it read them.

    Returning None is the production behaviour: `assembly_schedule_for_project` reads the
    project's own recorded decisions. Tests replace this seam to supply an offline set,
    including `NO_DECISIONS`.
    """
    return None


# ======================================================================================
# Small pure helpers.
# ======================================================================================
def _safe_mark(mark: str) -> str:
    value = _SAFE.sub("_", mark).strip("_")
    return value or "member"


def _sha256(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def _normalised(value: Any) -> str:
    return re.sub(r"\s+", "", str(value).strip().upper())


def _resolution_of(matcher: Any, token: str | None) -> tuple[dict | None, str]:
    """The catalogue row for `token`, and HOW it resolved.

    Only an EXACT resolution is a catalogue authority. A match()-only matcher is accepted
    (the local catalogue is one), but the row it returns must denote the requested token;
    a different section is reported as the suffix fallback it is.
    """
    if not isinstance(token, str) or not token.strip():
        return None, RESOLUTION_NONE
    token = token.strip()
    resolve = getattr(matcher, "resolve", None)
    if callable(resolve):
        outcome = resolve(token)
        resolution = getattr(outcome, "resolution", RESOLUTION_NONE)
        row = getattr(outcome, "catalogue_row", None)
        if row is None:
            return None, RESOLUTION_NONE
        return dict(row), str(resolution)
    match = getattr(matcher, "match", None)
    if not callable(match):
        raise ShopDrawingPackageRefused(
            SHOP_DRAWING_PACKAGE_MATCHER_REQUIRED,
            "the caller's section matcher exposes neither resolve() nor match().",
        )
    row = match(token)
    if row is None:
        return None, RESOLUTION_NONE
    name = row.get("name") if isinstance(row, Mapping) else None
    if isinstance(name, str) and _normalised(name) == _normalised(token):
        return dict(row), RESOLUTION_EXACT
    return dict(row), RESOLUTION_SUFFIX_FALLBACK


def _section_properties_for(matcher: Any):
    """The schedule's weight lookup: an EXACT row, or nothing at all.

    Returning nothing for a fallback is what keeps a substituted section from supplying a
    catalogue weight to a row whose identity the catalogue did not confirm.
    """
    def lookup(token: str):
        row, resolution = _resolution_of(matcher, token)
        return row if resolution == RESOLUTION_EXACT else None

    return lookup


def _page_number(page: Mapping[str, Any]) -> int | None:
    value = page.get("page_number")
    if isinstance(value, int) and not isinstance(value, bool) and value >= 1:
        return value
    return None


def _drawing_label(document: Any) -> str:
    number = getattr(document, "drawing_number", None)
    if isinstance(number, str) and number.strip():
        return number.strip()
    return str(getattr(document, "drawing_id", "drawing"))


def _page_drawing_label(document: Any, page: Mapping[str, Any]) -> str:
    """The drawing identity the PAGE itself prints, or the document's label.

    A document can carry several drawing numbers (an assembly set is one document, and
    each sheet prints its own). The page's own number is what a row citation must state;
    falling back to the document is the only honest answer when the page states none.
    """
    number = page.get("drawing_number")
    if isinstance(number, str) and number.strip():
        return number.strip()
    return _drawing_label(document)


def _citations(documents: Sequence[Any], schedule: AssemblySchedule, assembly: str):
    """Per-row source citations, from the recorded pages themselves.

    The first pass prefers a page whose OWN member row names this assembly. The second
    pass accepts any page that names the member, which is the member's own reading even
    when its placement came from a human decision. No citation is ever composed from a
    row's prose, and no page is chosen by position or recency.
    """
    row_sources: dict[str, str] = {}
    row_citations: dict[str, dict[str, Any]] = {}
    for row in schedule.rows:
        spellings = {str(value) for value in (row.drawing_tokens or (row.mark,))}
        spellings.add(row.mark)
        found = None
        for document in documents:
            for page in getattr(document, "pages", ()) or ():
                if not isinstance(page, Mapping):
                    continue
                label = _page_drawing_label(document, page)
                for member in page.get("raw_members") or ():
                    if not isinstance(member, Mapping):
                        continue
                    if member.get("mark") not in spellings:
                        continue
                    if member.get("assembly_reference") == assembly:
                        found = (label, page, member)
                        break
                if found is not None:
                    break
            if found is not None:
                break
        if found is None:
            for document in documents:
                for page in getattr(document, "pages", ()) or ():
                    if not isinstance(page, Mapping):
                        continue
                    label = _page_drawing_label(document, page)
                    for member in page.get("raw_members") or ():
                        if isinstance(member, Mapping) and member.get("mark") in spellings:
                            found = (label, page, member)
                            break
                    if found is not None:
                        break
                if found is not None:
                    break

        if found is None:
            row_sources[row.mark] = SOURCE_NOT_RECORDED
            continue
        label, page, _member = found
        number = _page_number(page)
        citation = f"{label} page {number}" if number is not None else label
        row_sources[row.mark] = citation
        row_citations[row.mark] = {
            "source_drawing": label,
            "source_page": number,
            "source_reference": citation,
            "revision": page.get("revision"),
        }
    return row_sources, row_citations


def _source_references(documents: Sequence[Any]) -> tuple[str, ...]:
    references: list[str] = []
    for document in documents:
        pages = [
            page for page in (getattr(document, "pages", ()) or ())
            if isinstance(page, Mapping)
        ]
        labels: list[str] = []
        for page in pages:
            label = _page_drawing_label(document, page)
            if label not in labels:
                labels.append(label)
        label = ", ".join(labels) if labels else _drawing_label(document)
        numbers = sorted(
            number for number in (_page_number(page) for page in pages)
            if number is not None
        )
        if numbers:
            text = (f"{label}: recorded reading, {len(numbers)} page(s), "
                    f"pages {numbers[0]}-{numbers[-1]}")
        else:
            text = f"{label}: recorded reading"
        if text not in references:
            references.append(text)
    return tuple(references)


def _decision_lines(schedule: AssemblySchedule) -> tuple[str, ...]:
    lines: list[str] = []
    for row in schedule.rows:
        if row.approved_section is not None:
            lines.append(
                f"{row.mark} section: captured {row.section!r} -> approved "
                f"{row.approved_section!r} ({row.section_provenance or 'NO PROVENANCE'})."
            )
        if row.approved_membership is not None:
            lines.append(
                f"{row.mark} assembly membership: captured "
                f"{list(row.stated_assemblies)} -> approved "
                f"{row.approved_membership!r} "
                f"({row.membership_provenance or 'NO PROVENANCE'})."
            )
        if row.identity_provenance is not None and row.drawing_tokens:
            lines.append(
                f"{row.mark} mark identity: captured spellings "
                f"{list(row.drawing_tokens)} -> {row.mark!r} "
                f"({row.identity_provenance})."
            )
    return tuple(lines)


def _member_rows(repository: Any, project_id: str) -> dict[str, Mapping] | None:
    """The project's persisted member rows by mark, or None when the read is unavailable."""
    read = getattr(repository, "member_rows_for_project", None)
    if not callable(read):
        return None
    rows: dict[str, Mapping] = {}
    for row in read(project_id) or ():
        if isinstance(row, Mapping) and isinstance(row.get("mark"), str):
            rows.setdefault(row["mark"], row)
    return rows


def _row_marks(row: AssemblyScheduleRow) -> tuple[str, ...]:
    marks = [row.mark]
    for spelling in row.drawing_tokens or ():
        if isinstance(spelling, str) and spelling not in marks:
            marks.append(spelling)
    return tuple(marks)


def _missing_fields(row: AssemblyScheduleRow) -> tuple[str, ...]:
    missing: list[str] = []
    if not (isinstance(row.section, str) and row.section.strip()):
        missing.append("section")
    length = row.length_mm
    if not (isinstance(length, (int, float)) and not isinstance(length, bool) and length > 0):
        missing.append("length_mm")
    quantity = row.quantity
    if not (isinstance(quantity, int) and not isinstance(quantity, bool) and quantity >= 1):
        missing.append("quantity")
    return tuple(missing)


def _extension_for(error: BaseException) -> str:
    return f"{type(error).__name__}: {error}"


def _grade_is_stated(row: AssemblyScheduleRow) -> bool:
    """Whether the row carries a grade the SOURCE stated.

    The schedule composer's own absence word is `NOT SPECIFIED`; it is not a grade and
    must never be reported as one.
    """
    return (
        isinstance(row.grade, str)
        and bool(row.grade.strip())
        and row.grade.strip().upper() != "NOT SPECIFIED"
    )


# ======================================================================================
# The package composition.
# ======================================================================================
def build_shop_drawing_package(
    project_id: str,
    assembly_reference: str,
    *,
    output_dir: str | Path | None = None,
    project_id_label: str | None = None,
    repository: Any = None,
    matcher: Any = None,
    decisions: Any = None,
    date: datetime.date,
) -> ShopDrawingPackage:
    """Build one pilot package from a project's recorded evidence, or refuse.

    `assembly_reference` is REQUIRED and is validated before any evidence read or filename
    construction. `date` is REQUIRED and must be the project's own recorded creation date;
    there is no fixture or "today" fallback. `repository` and `matcher` are injected in
    tests and default to the production store and catalogue matcher. The returned
    `zip_bytes` contains only the schedule, the generated member sheets and the manifest;
    no caller-supplied path is ever written.
    """
    if not isinstance(project_id, str) or not project_id.strip():
        raise ShopDrawingPackageRefused(
            SHOP_DRAWING_PACKAGE_PROJECT_REQUIRED,
            "the package requires a project id; none was supplied.",
        )
    project_id = project_id.strip()
    assembly = validate_assembly_reference(assembly_reference)
    if not isinstance(date, datetime.date) or isinstance(date, datetime.datetime):
        raise ShopDrawingPackageRefused(
            SHOP_DRAWING_PACKAGE_DATE_REQUIRED,
            "the package requires the project's recorded creation date; no fixture date, "
            "today's date or implied drawing issue date is substituted.",
        )
    resolved_label = project_id_label.strip() if (
        isinstance(project_id_label, str) and project_id_label.strip()
    ) else project_id

    store = repository if repository is not None else default_repository()
    section_matcher = matcher if matcher is not None else default_section_matcher()
    resolved_decisions = (
        decisions if decisions is not None else default_decisions_for_project(project_id)
    )

    # The evidence is read BEFORE anything is written. A project with no recorded reading
    # raises `AssemblyEvidenceUnavailable`, which the route states as itself.
    documents = recorded_documents_for_project(project_id, repository=store)
    schedule = assembly_schedule_for_project(
        project_id,
        assembly,
        repository=store,
        section_properties_for=_section_properties_for(section_matcher),
        grade=None,
        decisions=resolved_decisions,
    )

    status = (
        PACKAGE_STATUS_PILOT if schedule.state == ASSEMBLY_SCHEDULE_COMPLETE
        else PACKAGE_STATUS_INCOMPLETE
    )
    row_sources, row_citations = _citations(documents, schedule, assembly)
    member_rows = _member_rows(store, project_id)
    collision_groups = schedule.spelling_variants
    collision_marks = {mark for group in collision_groups for mark in group}

    blocked: list[PackageBlockedItem] = []
    missing_catalogue: list[tuple[str, str]] = []
    member_artifacts: list[PackageArtifact] = []
    eligible: list[tuple[Any, dict[str, Any]]] = []

    # ---- package-level statements of what was NOT supplied ---------------------------
    missing_grades = [row.mark for row in schedule.rows if not _grade_is_stated(row)]
    if missing_grades:
        blocked.append(PackageBlockedItem(
            GRADE_NOT_STATED,
            "the source states no grade for marks " + ", ".join(missing_grades)
            + "; the schedule and member sheets state NOT STATED.",
        ))
    blocked.append(PackageBlockedItem(
        SOURCE_LINE_WEIGHT_NOT_RECORDED,
        "source material-list line weights were not recorded by extraction; the "
        "schedule's source-line-weight column is NOT STATED. Catalogue kg/m values are "
        "never presented as source line weights.",
    ))
    blocked.append(PackageBlockedItem(
        WELD_NOTE_NOT_RECORDED,
        "no assembly-wide source weld note was recorded; the schedule states NOT STATED. "
        "No weld symbol, location or length is invented.",
    ))
    blocked.append(PackageBlockedItem(
        CONNECTION_DRAWINGS_NOT_INCLUDED,
        "connection drawings are not included in this pilot package; the reviewed "
        "connection path is not invoked and no placeholder connection is drawn.",
    ))
    blocked.append(PackageBlockedItem(
        ENGINEERING_VERIFICATION_NOT_PERFORMED,
        "no engineering or dimensional verification was performed; 7AG identity/integrity "
        "checks and 7AQ/7AR acceptance/packaging are not applied.",
    ))
    blocked.append(PackageBlockedItem(
        FABRICATION_READY_NOT_CLAIMED,
        "pilot review artifact only — never READY and never fabrication-ready.",
    ))
    if schedule.state != ASSEMBLY_SCHEDULE_COMPLETE:
        blocked.append(PackageBlockedItem(
            SCHEDULE_NOT_COMPLETE,
            f"the recorded evidence composes schedule state {schedule.state!r}; the "
            "package records it as unresolved and does not release it as COMPLETE.",
        ))
    if not schedule.rows:
        blocked.append(PackageBlockedItem(
            SCHEDULE_EMPTY,
            f"no recorded statement places a member in assembly {assembly!r}.",
        ))

    # ---- per-row eligibility ---------------------------------------------------------
    for row in schedule.rows:
        reasons: list[tuple[str, str]] = []
        source = row_sources.get(row.mark, SOURCE_NOT_RECORDED)
        citation = row_citations.get(row.mark, {})
        effective_section = row.approved_section or row.section

        if not row.placed:
            reasons.append((
                MEMBER_ROW_UNPLACED,
                f"{row.mark}: the recorded statements do not place this mark in "
                f"{assembly!r} ({row.membership_reason}); no sheet is drawn from an "
                "unresolved membership.",
            ))
        if row.mark in collision_marks:
            group = next((g for g in collision_groups if row.mark in g), (row.mark,))
            reasons.append((
                MEMBER_ROW_SPELLING_COLLISION,
                f"{row.mark}: this mark is one spelling of {list(group)}, which the "
                "schedule reports as a collision. The rows are not merged here, and no "
                "sheet is drawn until a human identity decision settles them.",
            ))
        if row.unresolved_conflicts:
            reasons.append((
                MEMBER_ROW_CONFLICTED,
                f"{row.mark}: unsettled conflicts: " + "; ".join(row.unresolved_conflicts),
            ))
        missing = _missing_fields(row)
        if missing:
            reasons.append((
                MEMBER_ROW_INCOMPLETE,
                f"{row.mark}: the schedule row is missing " + ", ".join(missing)
                + "; no sheet is drawn from an incomplete row.",
            ))

        if member_rows is None:
            reasons.append((
                MEMBER_ROWS_UNAVAILABLE,
                f"{row.mark}: the project's persisted member rows could not be read, so "
                "this member's review state cannot be established; no sheet is drawn.",
            ))
        else:
            persisted = [member_rows[mark] for mark in _row_marks(row) if mark in member_rows]
            if not persisted:
                reasons.append((
                    MEMBER_ROW_NOT_PERSISTED,
                    f"{row.mark}: no persisted member row carries this mark; no sheet is "
                    "drawn from a reading alone.",
                ))
            elif any(row_value.get("review_status") == "review_required"
                     for row_value in persisted):
                reasons.append((
                    MEMBER_ROW_REVIEW_REQUIRED,
                    f"{row.mark}: the persisted member is flagged review_required; it "
                    "must be resolved by a human before a sheet is drawn.",
                ))

        catalogue_row, resolution = _resolution_of(section_matcher, effective_section)
        if resolution == RESOLUTION_NONE:
            consequence = (
                f"{row.mark}: section {effective_section!r} is not in the catalogue; the "
                "member sheet and its catalogue weight are blocked."
            )
            missing_catalogue.append((str(effective_section or row.mark), consequence))
            reasons.append((CATALOGUE_SECTION_MISSING, consequence))
        elif resolution != RESOLUTION_EXACT:
            consequence = (
                f"{row.mark}: section {effective_section!r} resolved {resolution}, not "
                "EXACT; a substituted section is never drawn."
            )
            missing_catalogue.append((str(effective_section or row.mark), consequence))
            reasons.append((CATALOGUE_SECTION_NOT_EXACT, consequence))
        elif catalogue_row is None:
            consequence = (
                f"{row.mark}: section {effective_section!r} resolved EXACT with no row; "
                "no catalogue authority exists for a sheet."
            )
            missing_catalogue.append((str(effective_section or row.mark), consequence))
            reasons.append((CATALOGUE_SECTION_NOT_EXACT, consequence))

        if source == SOURCE_NOT_RECORDED or citation.get("source_page") is None:
            reasons.append((
                MEMBER_SHEET_SOURCE_NOT_RECORDED,
                f"{row.mark}: no recorded page with a page number names this mark, so a "
                "source-traceable sheet cannot be drawn.",
            ))

        if reasons:
            for code, detail in reasons:
                blocked.append(PackageBlockedItem(code, detail, mark=row.mark))
            continue

        eligible.append((row, citation))

    # The workload bound is checked BEFORE a directory is created or a sheet is rendered.
    if len(eligible) > MAX_MEMBER_SHEETS:
        raise ShopDrawingPackageRefused(
            SHOP_DRAWING_PACKAGE_MEMBER_LIMIT_EXCEEDED,
            f"the package would generate {len(eligible)} member sheets; the synchronous "
            f"pilot limit is {MAX_MEMBER_SHEETS}. No package was generated.",
        )

    output_dir = Path(output_dir) if output_dir is not None else Path(
        tempfile.mkdtemp(prefix="steelspec-shop-drawings-")
    )
    output_dir.mkdir(parents=True, exist_ok=True)
    for row, citation in eligible:
        try:
            member_artifacts.append(_member_sheet(
                row,
                output_dir=output_dir,
                matcher=section_matcher,
                material=row.grade if _grade_is_stated(row) else "NOT SPECIFIED",
                source=citation,
                revision=str(citation.get("revision") or "PILOT"),
                date=date,
            ))
        except Exception as error:  # noqa: BLE001 — every failure is a named blocker
            blocked.append(PackageBlockedItem(
                MEMBER_SHEET_BLOCKED,
                f"{row.mark}: member sheet not generated — {_extension_for(error)}",
                mark=row.mark,
            ))

    blocked.sort(key=lambda item: (item.code, item.mark or "", item.detail))
    member_artifacts.sort(key=lambda artifact: schedule.marks.index(artifact.mark)
                          if artifact.mark in schedule.marks else len(schedule.marks))

    # ---- the schedule sheet ----------------------------------------------------------
    sheet_blocked = _sheet_blocked_items(
        schedule, blocked, member_artifacts, missing_catalogue,
    )
    limitations = _limitations(schedule)
    schedule_pdf = build_assembly_schedule_pdf(
        schedule,
        assembly_reference=assembly,
        project_id=project_id,
        project_id_label=resolved_label,
        status=status,
        source_references=_source_references(documents),
        row_sources=row_sources,
        decisions=_decision_lines(schedule),
        source_weights_kg={},
        weight_source=None,
        weld_note=None,
        weld_sources=(),
        missing_catalogue=missing_catalogue,
        blocked_items=sheet_blocked,
        limitations=limitations,
    )
    schedule_path = output_dir / f"{_safe_mark(assembly)}-schedule.pdf"
    schedule_path.write_bytes(schedule_pdf)
    artifacts = [
        PackageArtifact(
            filename=schedule_path.name,
            sha256=_sha256(schedule_pdf),
            artifact_kind="ASSEMBLY_SCHEDULE",
        ),
        *member_artifacts,
    ]

    # ---- the manifest ---------------------------------------------------------------
    manifest = _manifest(
        status=status,
        schedule=schedule,
        project_id=project_id,
        project_id_label=resolved_label,
        assembly=assembly,
        documents=documents,
        row_sources=row_sources,
        row_citations=row_citations,
        decisions=_decision_lines(schedule),
        artifacts=artifacts,
        blocked=blocked,
        missing_catalogue=missing_catalogue,
        limitations=limitations,
        date=date,
    )
    manifest_bytes = (
        json.dumps(manifest, indent=2, sort_keys=True) + "\n"
    ).encode("utf-8")
    manifest_path = output_dir / "pilot-manifest.json"
    manifest_path.write_bytes(manifest_bytes)

    # ---- the ZIP --------------------------------------------------------------------
    zip_filename = f"{_safe_mark(assembly)}-pilot-package.zip"
    zip_bytes = _deterministic_zip([
        (schedule_path.name, schedule_pdf),
        *((artifact.filename,
           (output_dir / artifact.filename).read_bytes())
          for artifact in member_artifacts),
        (manifest_path.name, manifest_bytes),
    ])
    (output_dir / zip_filename).write_bytes(zip_bytes)

    status = status if status in PACKAGE_STATUSES else PACKAGE_STATUS_INCOMPLETE
    return ShopDrawingPackage(
        status=status,
        schedule_state=schedule.state,
        project_id=project_id,
        project_id_label=resolved_label,
        assembly_reference=assembly,
        artifacts=tuple(artifacts),
        blocked_items=tuple(blocked),
        manifest=manifest,
        manifest_bytes=manifest_bytes,
        zip_bytes=zip_bytes,
        zip_filename=zip_filename,
        output_dir=output_dir,
    )


def _member_sheet(
    row: AssemblyScheduleRow,
    *,
    output_dir: Path,
    matcher: Any,
    material: str,
    source: Mapping[str, Any],
    revision: str,
    date: datetime.date,
) -> PackageArtifact:
    """One single-part sheet through the existing renderer, or raise."""
    section_name = row.approved_section or row.section
    member_row = {
        "mark": row.mark,
        "section_name": section_name,
        "length_mm": row.length_mm,
        "grade": material,
        "quantity": row.quantity,
        "review_status": "extracted",
        "source_page": source.get("source_page"),
        "source_drawing_id": source.get("source_drawing"),
    }
    validated = real_member_to_validated_member(member_row, matcher)
    geometry = generate_geometry(validated)
    placement = MemberPlacement()
    placed = PlacedMember(
        mark=validated.mark,
        geometry=place_member_geometry(geometry, placement),
        placement=placement,
        validated_member=validated,
        quantity=row.quantity,
    )
    path = output_dir / f"{_safe_mark(row.mark)}-member.pdf"
    if path.exists():
        # Two distinct marks can sanitize to one filename. Overwriting one member's
        # sheet with another's would be a silent omission, so the second is refused and
        # recorded as a blocker instead.
        raise ValueError(
            f"the sanitized member filename {path.name!r} is already used by another "
            "member in this package; no sheet is drawn over another."
        )
    previous = _rl_config.invariant
    _rl_config.invariant = 1
    try:
        generate_placed_member_fabrication_drawing_pdf(
            placed,
            path,
            material=validated.material,
            revision=revision,
            date=date,
            pilot_marking=PILOT_REVIEW_MARKING,
        )
    finally:
        _rl_config.invariant = previous
    content = path.read_bytes()
    return PackageArtifact(
        filename=path.name,
        sha256=_sha256(content),
        artifact_kind="SINGLE_PART",
        mark=row.mark,
    )


def _sheet_blocked_items(
    schedule: AssemblySchedule,
    blocked: Sequence[PackageBlockedItem],
    artifacts: Sequence[PackageArtifact],
    missing_catalogue: Sequence[tuple[str, str]],
) -> list[str]:
    """Concise lines for the sheet; the manifest carries every full reason."""
    lines: list[str] = []
    generated = {artifact.mark for artifact in artifacts if artifact.mark}
    member_blocks = sorted({
        item.mark for item in blocked
        if item.mark and item.code in {
            MEMBER_SHEET_BLOCKED, MEMBER_ROW_UNPLACED, MEMBER_ROW_CONFLICTED,
            MEMBER_ROW_INCOMPLETE, MEMBER_ROW_SPELLING_COLLISION,
            MEMBER_ROW_REVIEW_REQUIRED, MEMBER_ROW_NOT_PERSISTED,
            MEMBER_ROWS_UNAVAILABLE, MEMBER_SHEET_SOURCE_NOT_RECORDED,
            CATALOGUE_SECTION_MISSING, CATALOGUE_SECTION_NOT_EXACT,
        }
    })
    if member_blocks:
        lines.append(
            "MEMBER SHEETS BLOCKED: " + ", ".join(member_blocks)
            + " — see the manifest for each exact reason."
        )
    if missing_catalogue:
        lines.append(
            "CATALOGUE SECTIONS: " + ", ".join(section for section, _ in missing_catalogue)
            + " — no member sheet or catalogue weight is claimed for them."
        )
    if generated:
        lines.append("MEMBER SHEETS PRODUCED: " + ", ".join(sorted(generated)) + ".")
    lines.extend([
        "CONNECTION DRAWINGS: none included in this pilot package.",
        "SOURCE LINE WEIGHTS: not recorded — NOT STATED.",
        "WELD NOTE: not recorded — NOT STATED.",
        "VERIFICATION: none performed; identity/integrity and engineering/dimensional "
        "verification are not claimed.",
        "STATUS: PILOT — never READY or fabrication-ready.",
    ])
    return lines


def _limitations(schedule: AssemblySchedule) -> tuple[str, ...]:
    limitations = [
        "This is a PILOT REVIEW package. It is NOT FOR CONSTRUCTION and is not a "
        "fabrication-ready package.",
        "No engineering or dimensional verification was performed.",
        "Connection drawings are not included.",
        "Source material-list line weights and any assembly-wide weld note were not "
        "recorded by extraction; those schedule cells state NOT STATED.",
        "A member sheet's shop material list uses the catalogue row the member's section "
        "resolved to (only when that resolution is EXACT). It is not a source line weight.",
        "The title-block date is the project's recorded creation date, not a drawing "
        "issue date.",
    ]
    if schedule.state != ASSEMBLY_SCHEDULE_COMPLETE:
        limitations.append(
            f"The recorded evidence composes schedule state {schedule.state!r}; no "
            "decision is made here to settle it."
        )
    return tuple(limitations)


def _row_projection(
    row: AssemblyScheduleRow,
    *,
    row_sources: Mapping[str, str],
    row_citations: Mapping[str, Mapping[str, Any]],
) -> dict[str, Any]:
    citation = dict(row_citations.get(row.mark, {}))
    return {
        "mark": row.mark,
        "section": row.section,
        "approved_section": row.approved_section,
        "length_mm": row.length_mm,
        "quantity": row.quantity,
        "grade": row.grade,
        "unit_weight_kg_per_m": row.unit_weight_kg_per_m,
        "total_weight_kg": row.total_weight_kg,
        "membership_state": row.membership_state,
        "membership_reason": row.membership_reason,
        "stated_assemblies": list(row.stated_assemblies),
        "approved_membership": row.approved_membership,
        "drawing_tokens": list(row.drawing_tokens),
        "identity_provenance": row.identity_provenance,
        "section_provenance": row.section_provenance,
        "membership_provenance": row.membership_provenance,
        "conflicts": list(row.conflicts),
        "unresolved_conflicts": list(row.unresolved_conflicts),
        "statements": list(row.statements),
        "source_reference": row_sources.get(row.mark, SOURCE_NOT_RECORDED),
        "source_drawing": citation.get("source_drawing"),
        "source_page": citation.get("source_page"),
        "source_revision": citation.get("revision"),
    }


def _manifest(
    *,
    status: str,
    schedule: AssemblySchedule,
    project_id: str,
    project_id_label: str,
    assembly: str,
    documents: Sequence[Any],
    row_sources: Mapping[str, str],
    row_citations: Mapping[str, Mapping[str, Any]],
    decisions: Sequence[str],
    artifacts: Sequence[PackageArtifact],
    blocked: Sequence[PackageBlockedItem],
    missing_catalogue: Sequence[tuple[str, str]],
    limitations: Sequence[str],
    date: datetime.date,
) -> dict[str, Any]:
    return {
        "schema": PACKAGE_SCHEMA,
        "status": status,
        "status_meaning": PACKAGE_SCOPE_STATEMENT,
        "assembly": {
            "project_id": project_id,
            "project_id_label": project_id_label,
            "assembly_reference": assembly,
            "schedule_state": schedule.state,
        },
        "package_date": date.isoformat(),
        "weight_basis": {
            "kind": "SOURCE_LINE_TOTAL_NOT_RECORDED",
            "note": (
                "Source material-list line weights were not recorded by extraction. The "
                "schedule's source-line-weight column is NOT STATED. Catalogue kg/m "
                "values appear only inside a member sheet's shop material list where the "
                "section resolved EXACTLY, and are not source line totals."
            ),
        },
        "weld_note": {
            "status": "NOT RECORDED",
            "note": (
                "No assembly-wide source weld note was recorded by extraction. No weld "
                "symbol, location or length is invented."
            ),
        },
        "source_references": list(_source_references(documents)),
        "decisions": list(decisions),
        "schedule_rows": [
            _row_projection(row, row_sources=row_sources, row_citations=row_citations)
            for row in schedule.rows
        ],
        "artifacts": [
            {
                "filename": artifact.filename,
                "artifact_kind": artifact.artifact_kind,
                "mark": artifact.mark,
                "sha256": artifact.sha256,
            }
            for artifact in artifacts
        ],
        "missing_catalogue_sections": [
            {"section": section, "consequence": consequence}
            for section, consequence in missing_catalogue
        ],
        "blocked_items": [
            {"code": item.code, "detail": item.detail, "mark": item.mark}
            for item in blocked
        ],
        "limitations": list(limitations),
    }


def _deterministic_zip(files: Iterable[tuple[str, bytes]]) -> bytes:
    """A ZIP with fixed entry timestamps and sorted names, so builds are byte-identical."""
    import io

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, content in sorted(files, key=lambda item: item[0]):
            info = zipfile.ZipInfo(filename=name, date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            archive.writestr(info, content)
    return buffer.getvalue()
