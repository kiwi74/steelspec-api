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
from app.cad_engine.schedule_content_evidence import (
    build_schedule_evidence,
    project_wide_projection,
)
from app.production_source_byte_identity import (
    SOURCE_BYTE_IDENTITY_MALFORMED,
    SOURCE_BYTE_IDENTITY_MISMATCH,
    SOURCE_DOCUMENT_BYTES_UNAVAILABLE,
    SOURCE_DOCUMENT_IDENTITY_SCHEMA,
    SourceDocumentIdentityRefused,
    check_project_source_identities,
    check_source_byte_identity,
    validate_project_source_identity_block,
)
from app.cad_engine.source_byte_identity import (
    SOURCE_BYTE_CLAIM_MATCH,
    SOURCE_BYTE_CLAIM_NOT_ESTABLISHED,
    SOURCE_BYTE_MATCH,
    SOURCE_BYTE_NON_CLAIMS,
)
from app.drawing_generator.assembly_schedule_sheet import build_assembly_schedule_pdf
from app.drawing_generator.interface import generate_placed_member_fabrication_drawing_pdf
from app.production_assembly_schedule import (
    NO_DECISIONS,
    SOURCE_SCOPE_PAGE_INVALID,
    ScheduleScopeRefused,
    SourceDocumentAddress,
    SourceDocumentScope,
    assembly_schedule_for_project,
    assembly_schedule_for_scope,
    assert_source_scope_current,
    recorded_documents_for_project,
    resolve_source_document_scope,
)

__all__ = [
    "MAX_ASSEMBLY_REFERENCE_LENGTH",
    "MAX_MEMBER_SHEETS",
    "SHOP_DRAWING_PACKAGE_ASSEMBLY_INVALID",
    "SHOP_DRAWING_PACKAGE_ASSEMBLY_TOO_LONG",
    "SHOP_DRAWING_PACKAGE_DATE_REQUIRED",
    "SHOP_DRAWING_PACKAGE_MEMBER_LIMIT_EXCEEDED",
    "validate_assembly_reference",
    "PACKAGE_SCHEMA",
    "PACKAGE_STATUS_PILOT",
    "PACKAGE_STATUS_INCOMPLETE",
    "PACKAGE_STATUSES",
    "PACKAGE_SCOPE_STATEMENT",
    "PILOT_REVIEW_MARKING",
    "PILOT_DATE",
    "SHOP_DRAWING_PACKAGE_ASSEMBLY_REQUIRED",
    "SHOP_DRAWING_PACKAGE_PROJECT_REQUIRED",
    "SHOP_DRAWING_PACKAGE_MATCHER_REQUIRED",
    "ShopDrawingPackageRefused",
    "PackageArtifact",
    "PackageBlockedItem",
    "ShopDrawingPackage",
    "build_shop_drawing_package",
    "default_repository",
    "default_section_matcher",
    "default_decisions_for_project",
    "default_source_reader",
    "SOURCE_BYTE_IDENTITY_NOT_ESTABLISHED",
    "SHOP_DRAWING_PACKAGE_SOURCE_BYTE_MISMATCH",
    "SHOP_DRAWING_PACKAGE_SOURCE_BYTE_MALFORMED",
    "SHOP_DRAWING_PACKAGE_SCHEDULE_CONTENT_VERIFICATION_FAILED",
    # A007 component-drawing delivery. A SEPARATE artifact contract from both shop-drawing
    # schemas: a component sheet is not a package and is never placed in either ZIP.
    "COMPONENT_DRAWING_SCHEMA",
    "COMPONENT_DRAWING_STATUS_INCOMPLETE",
    "COMPONENT_DRAWING_VERIFICATION_IDENTITY_TEXT_PRESENT",
    "COMPONENT_DRAWING_ASSEMBLY",
    "COMPONENT_DRAWING_MARK_NOT_STATED",
    "COMPONENT_DRAWING_QUANTITY_CONFLICT",
    "COMPONENT_DRAWING_SOURCE_IDENTITY_MISMATCH",
    "COMPONENT_DRAWING_ROW_MISMATCH",
    "COMPONENT_DRAWING_VERIFICATION_FAILED",
    "COMPONENT_DRAWING_SCOPE_FIELD_REFUSED",
    "COMPONENT_DRAWING_SCOPE_REQUIRED",
    "COMPONENT_DRAWING_PAGE_REFUSED",
    "ComponentDrawingBundleRefused",
    "ComponentDrawingBundle",
    "build_component_drawing_bundle",
]

PACKAGE_SCHEMA = "steelspec-production-shop-drawing-package-1"
#: A source-scoped package is a different artifact contract. The new schema string means
#: an older reader cannot mistake it for the project-wide package.
PACKAGE_SCHEMA_SCOPED = "steelspec-production-shop-drawing-package-4"
SCHEDULE_SCOPE_SCHEMA = "steelspec-schedule-source-scope-1"

#: `READY` is deliberately absent. This module cannot return a fabrication-readiness
#: status, and no caller may mistake a pilot review package for one.
PACKAGE_STATUS_PILOT = "PILOT"
PACKAGE_STATUS_INCOMPLETE = "INCOMPLETE"
PACKAGE_STATUSES = (PACKAGE_STATUS_PILOT, PACKAGE_STATUS_INCOMPLETE)

PILOT_REVIEW_MARKING = "PILOT REVIEW — NOT FOR CONSTRUCTION"

#: The fixed date used by offline callers that do not supply one. Production passes the
#: project's own recorded creation date, so the value is never "today" and repeated
#: builds are byte-identical.
PILOT_DATE = datetime.date(2018, 4, 30)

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
#: The package date must be a real calendar date from the caller. A missing or datetime
#: value is refused; the HTTP route always passes the project's own recorded date.
SHOP_DRAWING_PACKAGE_DATE_REQUIRED = "SHOP_DRAWING_PACKAGE_DATE_REQUIRED"
SHOP_DRAWING_PACKAGE_MEMBER_LIMIT_EXCEEDED = (
    "SHOP_DRAWING_PACKAGE_MEMBER_LIMIT_EXCEEDED"
)
#: One synchronous HTTP request renders every eligible member sheet. This bound keeps the
#: request finite and predictable; it is a workload bound, not an engineering limit.
MAX_MEMBER_SHEETS = 40
#: The assembly identifier is caller input and becomes part of filenames. It is admitted
#: only as a simple printed 1-64 character mark; path separators, control characters,
#: quotes and other punctuation are refused before any read or file is written.
MAX_ASSEMBLY_REFERENCE_LENGTH = 64
ASSEMBLY_REFERENCE_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 ._#-]*$")


def validate_assembly_reference(value: object) -> str:
    """The assembly mark as admitted input, or a named refusal (never sanitized)."""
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
SHOP_DRAWING_PACKAGE_PROJECT_REQUIRED = "SHOP_DRAWING_PACKAGE_PROJECT_REQUIRED"
SHOP_DRAWING_PACKAGE_MATCHER_REQUIRED = "SHOP_DRAWING_PACKAGE_MATCHER_REQUIRED"
SHOP_DRAWING_PACKAGE_SCOPE_FIELD_REFUSED = "SHOP_DRAWING_PACKAGE_SCOPE_FIELD_REFUSED"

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
PROJECT_WIDE_SCHEDULE_CONFLICTED = "PROJECT_WIDE_SCHEDULE_CONFLICTED"
MEMBER_SHEETS_NOT_INCLUDED_IN_SCOPE = "MEMBER_SHEETS_NOT_INCLUDED_IN_SCOPE"
SHOP_DRAWING_PACKAGE_SCHEDULE_CONTENT_VERIFICATION_FAILED = (
    "SHOP_DRAWING_PACKAGE_SCHEDULE_CONTENT_VERIFICATION_FAILED")
SHOP_DRAWING_PACKAGE_SOURCE_IDENTITY_VERIFICATION_FAILED = (
    "SHOP_DRAWING_PACKAGE_SOURCE_IDENTITY_VERIFICATION_FAILED")
#: STAGE 51K4 — retained as vocabulary, but no longer emitted by either production
#: builder: an unavailable source read is a REFUSAL, not a blocker inside a package.
#: The A006 diagnostic pilot states its own `source_identity = NOT_VERIFIED` block instead.
SOURCE_BYTE_IDENTITY_NOT_ESTABLISHED = "SOURCE_BYTE_IDENTITY_NOT_ESTABLISHED"
#: Route-facing aliases. The check module owns the code strings; these names make the
#: package's refusal vocabulary explicit.
SHOP_DRAWING_PACKAGE_SOURCE_BYTE_MISMATCH = SOURCE_BYTE_IDENTITY_MISMATCH
SHOP_DRAWING_PACKAGE_SOURCE_BYTE_MALFORMED = SOURCE_BYTE_IDENTITY_MALFORMED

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
    #: Set only for a source-scoped package. The ordinary project-wide package keeps all
    #: four at their defaults, so its shape and bytes are unchanged.
    scoped_schedule_state: str | None = None
    project_wide_schedule_state: str | None = None
    source_scope: Mapping[str, Any] | None = None
    project_wide_acceptance: bool = False
    source_byte_identity: Mapping[str, Any] | None = None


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


def default_source_reader(storage_path: str) -> bytes:
    """The production source-object reader: the bounded `uploads` download.

    Imported on use. The path is the document row's own `storage_path`, resolved by the
    scope; it is never a caller path.
    """
    from app.production_source_byte_identity import MAX_SOURCE_DOCUMENT_BYTES
    from app.storage_download import download_from_uploads

    return download_from_uploads(
        storage_path, max_bytes=MAX_SOURCE_DOCUMENT_BYTES)


# ======================================================================================
# Small pure helpers.
# ======================================================================================
def _safe_mark(mark: str) -> str:
    value = _SAFE.sub("_", mark).strip("_")
    return value or "member"


def _sha256(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def _discard(paths: Iterable[Path]) -> None:
    """Remove every path this build wrote, ignoring paths that never appeared."""
    for path in paths:
        path.unlink(missing_ok=True)


def _write_atomic(path: Path, content: bytes) -> None:
    """Write `content` to `path` via a sibling temporary file and an atomic rename.

    STAGE 51K4 — a refusal or a renderer/verification failure must not leave a partially
    written artifact at the name a caller would mistake for a delivered one. The temporary
    file is removed on any failure and the final name appears only after a complete write.
    """
    staging = path.with_name(f".{path.name}.partial")
    try:
        staging.write_bytes(content)
        staging.replace(path)
    except BaseException:
        staging.unlink(missing_ok=True)
        raise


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
    """A label for the DOCUMENT as a record — never a drawing number.

    `RecordedDocument.drawing_number` is derived from the first page that printed one. It
    is a recorded observation about a PAGE, so it is never promoted here to a
    document-level number and never borrowed by a page that printed none.
    """
    document_id = getattr(document, "document_id", None)
    if isinstance(document_id, str) and document_id.strip():
        return f"document {document_id.strip()}"
    return str(getattr(document, "drawing_id", "drawing"))


def _page_drawing_label(document: Any, page: Mapping[str, Any]) -> str:
    """The drawing identity the PAGE itself prints, or an explicit 'not stated' label.

    A document can carry several drawing numbers (an assembly set is one document, and
    each sheet prints its own). The page's own number is what a row citation must state.
    When the page states none, the citation says so — it does NOT borrow the document's
    first-page number and present it as if this page printed it.
    """
    number = page.get("drawing_number")
    if isinstance(number, str) and number.strip():
        return number.strip()
    page_number = _page_number(page)
    suffix = f" page {page_number}" if page_number is not None else ""
    return f"{_drawing_label(document)}{suffix} (PAGE DRAWING NUMBER NOT STATED)"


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
    date: datetime.date = PILOT_DATE,
    source_scope: SourceDocumentAddress | Mapping[str, Any] | None = None,
    source_reader: Any = None,
) -> ShopDrawingPackage:
    """Build one pilot package from a project's recorded evidence, or refuse.

    `assembly_reference` is REQUIRED and is never derived. `repository` and `matcher` are
    injected in tests and default to the production store and catalogue matcher. The
    returned `zip_bytes` contains only the schedule, the generated member sheets and the
    manifest; no caller-supplied path is ever written.

    SOURCE-BYTE POLICY (Stage 51K4). A shop-drawing package is fabrication-related output.
    BOTH paths require a verified MATCH for every contributing document: a scoped package
    hashes the addressed document's actual bytes, and a project-wide package hashes every
    contributing document's actual bytes. Missing, unreadable or mismatched bytes REFUSE
    before output exists, with no package and no partial artifact. `UNAVAILABLE` is not a
    delivered blocker — it is a refusal. The offline diagnostic artifact is a separate
    module (`app.cad_engine.a006_pilot`) and declares its own non-verified source identity.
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
            "the package requires the project's recorded creation date as a calendar "
            "date; no today's date or implied drawing issue date is substituted.",
        )
    resolved_label = project_id_label.strip() if (
        isinstance(project_id_label, str) and project_id_label.strip()
    ) else project_id

    store = repository if repository is not None else default_repository()
    section_matcher = matcher if matcher is not None else default_section_matcher()
    resolved_decisions = (
        decisions if decisions is not None else default_decisions_for_project(project_id)
    )

    resolved_scope = None
    scoped = None
    try:
        scoped_address = _scope_address(source_scope)
    except ScheduleScopeRefused as refused:
        # An invalid/partial address is a caller-claim refusal, exactly like the other
        # scope refusals this builder raises; it must never escape as an unhandled error.
        raise ShopDrawingPackageRefused(refused.code, refused.statement) from None
    if scoped_address is not None:
        try:
            resolved_scope = resolve_source_document_scope(
                project_id, scoped_address,
                assembly_reference=assembly, repository=store,
            )
        except ScheduleScopeRefused as refused:
            raise ShopDrawingPackageRefused(refused.code, refused.statement) from None

    # The evidence is read BEFORE anything is written. A project with no recorded reading
    # raises `AssemblyEvidenceUnavailable`, which the route states as itself. The scoped
    # path does not need this project-wide document read; it composes the scoped schedule
    # from the identified document only.
    # A project-wide schedule is composed over EVERY recorded document, so every one of
    # them must be identified — not only a document a caller could have named. The
    # document row's own content hash, page count and storage address are read here; the
    # drawing row's page count is deliberately not used as the source's count.
    project_documents = (
        None if resolved_scope is not None
        else recorded_documents_for_project(
            project_id, repository=store, with_document_identity=True)
    )
    project_schedule = assembly_schedule_for_project(
        project_id,
        assembly,
        repository=store,
        section_properties_for=_section_properties_for(section_matcher),
        grade=None,
        decisions=resolved_decisions,
    )
    if resolved_scope is not None:
        try:
            scoped = assembly_schedule_for_scope(
                project_id, assembly, resolved_scope,
                repository=store,
                section_properties_for=_section_properties_for(section_matcher),
                grade=None,
                decisions=NO_DECISIONS,
            )
            # The last evidence read before ANY output file is created. The scoped
            # schedule and the manifest's identity must both describe this snapshot; a
            # change during composition refuses here, leaving no partial package.
            assert_source_scope_current(
                project_id, resolved_scope, repository=store)
        except ScheduleScopeRefused as refused:
            raise ShopDrawingPackageRefused(refused.code, refused.statement) from None
        documents = (scoped.document,)
        schedule = scoped.schedule
        resolved_decisions = NO_DECISIONS
    else:
        documents = project_documents
        schedule = project_schedule

    # The workload bound is checked BEFORE a directory is created or a sheet is rendered.
    if resolved_scope is None:
        placed_rows = sum(1 for row in schedule.rows if row.placed)
        if placed_rows > MAX_MEMBER_SHEETS:
            raise ShopDrawingPackageRefused(
                SHOP_DRAWING_PACKAGE_MEMBER_LIMIT_EXCEEDED,
                f"the package would generate up to {placed_rows} member sheets; the "
                f"synchronous pilot limit is {MAX_MEMBER_SHEETS}. No package was "
                "generated.",
            )

    # ---- source-byte identity (BOTH paths; before ANY output) -----------------------
    # Scoped: the scope's storage path and hash were just re-proven against the store. Read
    # that exact object once and hash it. Only a MATCH may produce a package: an
    # unavailable read is a REFUSAL, not a blocker inside a delivered package, because a
    # shop-drawing package is fabrication-related output and must never be mistaken for a
    # source-verified one. The refusal happens before output_dir is created.
    #
    # Project-wide: EVERY document the schedule was composed from is read and checked. A
    # document that is unbound, unproven, unreadable, out of range or internally
    # inconsistent refuses the build — there is no fallback to unverified captures
    # presented as source-backed evidence.
    source_reader_for_build = (
        source_reader if source_reader is not None else default_source_reader)
    source_byte_identity = None
    project_source_identities = None
    if resolved_scope is not None:
        source_byte_identity = check_source_byte_identity(
            resolved_scope, reader=source_reader_for_build)
        if source_byte_identity.status != SOURCE_BYTE_MATCH:
            raise ShopDrawingPackageRefused(
                source_byte_identity.refusal_code
                or SOURCE_DOCUMENT_BYTES_UNAVAILABLE,
                source_byte_identity.statement,
            )
    else:
        try:
            project_source_identities = check_project_source_identities(
                documents, reader=source_reader_for_build)
        except SourceDocumentIdentityRefused as refused:
            raise ShopDrawingPackageRefused(
                refused.code, refused.statement) from None
        source_documents_block = project_source_identities.manifest_block()
        valid_block, block_errors = validate_project_source_identity_block(
            source_documents_block)
        if not valid_block:
            raise ShopDrawingPackageRefused(
                SHOP_DRAWING_PACKAGE_SOURCE_IDENTITY_VERIFICATION_FAILED,
                "the project source-identity block did not validate ("
                + "; ".join(block_errors) + "); no package is released.",
            )
    if resolved_scope is not None:
        source_documents_block = _scoped_source_documents_block(
            resolved_scope, source_byte_identity)

    output_dir = Path(output_dir) if output_dir is not None else Path(
        tempfile.mkdtemp(prefix="steelspec-shop-drawings-")
    )
    output_dir.mkdir(parents=True, exist_ok=True)

    # A scope-local COMPLETE never upgrades the package: the status follows the
    # PROJECT-WIDE schedule. For the unscoped path this is the same schedule as before.
    status = (
        PACKAGE_STATUS_PILOT
        if project_schedule.state == ASSEMBLY_SCHEDULE_COMPLETE
        else PACKAGE_STATUS_INCOMPLETE
    )
    row_sources, row_citations = _citations(documents, schedule, assembly)
    member_rows = None if resolved_scope is not None else _member_rows(store, project_id)
    collision_groups = (
        project_schedule.spelling_variants
        if resolved_scope is not None else schedule.spelling_variants
    )
    collision_marks = {mark for group in collision_groups for mark in group}

    blocked: list[PackageBlockedItem] = []
    missing_catalogue: list[tuple[str, str]] = []
    member_artifacts: list[PackageArtifact] = []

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
    if project_schedule.state != ASSEMBLY_SCHEDULE_COMPLETE:
        blocked.append(PackageBlockedItem(
            SCHEDULE_NOT_COMPLETE,
            f"the recorded evidence composes schedule state "
            f"{project_schedule.state!r}; the package records it as unresolved and does "
            "not release it as COMPLETE.",
        ))
    if not schedule.rows:
        blocked.append(PackageBlockedItem(
            SCHEDULE_EMPTY,
            f"no recorded statement places a member in assembly {assembly!r}.",
        ))
    if resolved_scope is not None:
        blocked.append(PackageBlockedItem(
            MEMBER_SHEETS_NOT_INCLUDED_IN_SCOPE,
            "a source-scoped package contains the schedule sheet only; member sheets are "
            "not included and no member is released by this scope.",
        ))
        if project_schedule.state != ASSEMBLY_SCHEDULE_COMPLETE:
            blocked.append(PackageBlockedItem(
                PROJECT_WIDE_SCHEDULE_CONFLICTED,
                _project_wide_conflict_statement(project_schedule),
            ))

    # ---- per-row eligibility ---------------------------------------------------------
    for row in schedule.rows:
        if resolved_scope is not None:
            # A source-scoped package is schedule-only. No member sheet is released from
            # a scope the project-wide evidence may contradict.
            continue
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
    scope_mapping = (
        _scope_mapping(resolved_scope, project_schedule)
        if resolved_scope is not None else None
    )
    schedule_evidence = (
        build_schedule_evidence(scope_mapping, schedule, project_schedule)
        if resolved_scope is not None else None
    )
    if resolved_scope is not None:
        sheet_blocked.append(
            "SOURCE-SCOPED SCHEDULE: complete only within the declared source page; the "
            "project-wide schedule is not accepted and no member sheet is released."
        )
    limitations = list(_limitations(schedule))
    if resolved_scope is not None:
        limitations.extend(_scope_limitations(
            resolved_scope, project_schedule, source_byte_identity))
    try:
        schedule_pdf = build_assembly_schedule_pdf(
            schedule,
            assembly_reference=assembly,
            project_id=project_id,
            project_id_label=resolved_label,
            status=status,
            source_references=(
                _scope_source_references(resolved_scope)
                if resolved_scope is not None else _source_references(documents)
            ),
            row_sources=row_sources,
            decisions=_decision_lines(schedule),
            source_weights_kg={},
            weight_source=None,
            weld_note=None,
            weld_sources=(),
            missing_catalogue=missing_catalogue,
            blocked_items=sheet_blocked,
            limitations=limitations,
            source_scope=scope_mapping,
            project_wide_schedule_state=(
                project_schedule.state if resolved_scope is not None else None
            ),
            content_evidence=schedule_evidence,
        )
    except BaseException:
        # STAGE 51K4 — a schedule renderer failure must not leave the member sheets the
        # package had already rendered behind as apparent output.
        _discard(output_dir / artifact.filename for artifact in member_artifacts)
        raise
    schedule_path = output_dir / f"{_safe_mark(assembly)}-schedule.pdf"
    _write_atomic(schedule_path, schedule_pdf)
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
        source_scope=scope_mapping,
        scoped_schedule_state=(
            schedule.state if resolved_scope is not None else None
        ),
        project_wide_schedule=(
            project_schedule if resolved_scope is not None else None
        ),
        schedule_evidence=schedule_evidence,
        source_byte_identity=(
            source_byte_identity.manifest_block()
            if source_byte_identity is not None else None
        ),
        source_documents=source_documents_block,
    )
    manifest_bytes = (
        json.dumps(manifest, indent=2, sort_keys=True) + "\n"
    ).encode("utf-8")

    # ---- the scoped content gate ----------------------------------------------------
    # The PDF and manifest bytes are complete in memory. Verify them BEFORE the manifest
    # or ZIP is written; on failure the already-written schedule PDF is removed and no
    # package is released.
    if resolved_scope is not None:
        from app.cad_engine.drawing_output_verification import (
            SCHEDULE_ARTIFACT_STATUS_INTEGRITY_VERIFIED,
            verify_assembly_schedule_artifact,
        )

        expected_scope = {
            "project_id": project_id,
            "document_id": resolved_scope.document_id,
            "content_sha256": resolved_scope.content_sha256,
            "drawing_id": resolved_scope.drawing_id,
            "drawing_set_id": resolved_scope.drawing_set_id,
            "drawing_number": resolved_scope.drawing_number,
            "revision": resolved_scope.revision,
            "document_revision_label": resolved_scope.document_revision_label,
            "page_number": resolved_scope.page_number,
            "page_numbers": list(resolved_scope.page_numbers),
            "page_count": resolved_scope.page_count,
            "selected_drawing_id": resolved_scope.selected_drawing_id,
            "evidence_fingerprint": resolved_scope.evidence_fingerprint,
            "project_wide": project_wide_projection(project_schedule),
        }
        verification = verify_assembly_schedule_artifact(
            schedule_pdf_bytes=schedule_pdf,
            manifest=manifest,
            manifest_bytes=manifest_bytes,
            schedule_pdf_filename=schedule_path.name,
            expected_assembly_reference=assembly,
            expected_scope=expected_scope,
            expected_pages=list(scoped.document.pages),
            source_document_bytes=(
                source_byte_identity.source_bytes
                if source_byte_identity is not None
                and source_byte_identity.status == SOURCE_BYTE_MATCH else None
            ),
            delivered_artifact_bytes={
                schedule_path.name: schedule_pdf,
                "pilot-manifest.json": manifest_bytes,
            },
        )
        if verification.verification_status != (
                SCHEDULE_ARTIFACT_STATUS_INTEGRITY_VERIFIED):
            _discard([schedule_path,
                      *(output_dir / artifact.filename
                        for artifact in member_artifacts)])
            failed = ", ".join(sorted(
                {check.code for check in verification.failures}))
            raise ShopDrawingPackageRefused(
                SHOP_DRAWING_PACKAGE_SCHEDULE_CONTENT_VERIFICATION_FAILED,
                "the scoped schedule did not verify as INTEGRITY_VERIFIED"
                + (f" ({failed})" if failed else "")
                + "; no package is released.",
            )

    manifest_path = output_dir / "pilot-manifest.json"
    try:
        _write_atomic(manifest_path, manifest_bytes)

        # ---- the ZIP ----------------------------------------------------------------
        zip_filename = f"{_safe_mark(assembly)}-pilot-package.zip"
        zip_bytes = _deterministic_zip([
            (schedule_path.name, schedule_pdf),
            *((artifact.filename,
               (output_dir / artifact.filename).read_bytes())
              for artifact in member_artifacts),
            (manifest_path.name, manifest_bytes),
        ])
        _write_atomic(output_dir / zip_filename, zip_bytes)
    except BaseException:
        # STAGE 51K4 — no schedule, member sheet or manifest survives a packaging failure.
        _discard([schedule_path, manifest_path,
                  output_dir / f"{_safe_mark(assembly)}-pilot-package.zip",
                  *(output_dir / artifact.filename
                    for artifact in member_artifacts)])
        raise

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
        scoped_schedule_state=(
            schedule.state if resolved_scope is not None else None
        ),
        project_wide_schedule_state=(
            project_schedule.state if resolved_scope is not None else None
        ),
        source_scope=scope_mapping,
        project_wide_acceptance=False,
        source_byte_identity=(
            source_byte_identity.manifest_block()
            if source_byte_identity is not None else None
        ),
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
    # STAGE 51K4 — render to a sibling partial name and publish atomically. A renderer that
    # fails mid-write leaves no file at the delivered name.
    staged = path.with_name(f".{path.stem}.partial{path.suffix}")
    previous = _rl_config.invariant
    _rl_config.invariant = 1
    try:
        generate_placed_member_fabrication_drawing_pdf(
            placed,
            staged,
            material=validated.material,
            revision=revision,
            date=date,
            pilot_marking=PILOT_REVIEW_MARKING,
        )
        content = staged.read_bytes()
        staged.replace(path)
    except BaseException:
        staged.unlink(missing_ok=True)
        raise
    finally:
        _rl_config.invariant = previous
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
        # Pages that name this mark under a DIFFERENT assembly. They are excluded from
        # `statements` (they say nothing about this assembly) but cited here, so the
        # contradiction already reported by membership_state/stated_assemblies is checkable.
        "contradicting_statements": list(row.contradicting_statements),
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
    source_scope: Mapping[str, Any] | None = None,
    scoped_schedule_state: str | None = None,
    project_wide_schedule: AssemblySchedule | None = None,
    schedule_evidence: Mapping[str, Any] | None = None,
    source_byte_identity: Mapping[str, Any] | None = None,
    source_documents: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    manifest: dict[str, Any] = {
        "schema": PACKAGE_SCHEMA_SCOPED if source_scope is not None else PACKAGE_SCHEMA,
        "status": status,
        "status_meaning": PACKAGE_SCOPE_STATEMENT,
        # THIS BUILDER NEVER PRODUCES A DESIGN-SOURCE DERIVATION. It composes from the
        # project's recorded documents through `assembly_schedule_for_project`, which
        # refuses DESIGN_SOURCE_GENERATION authority. The statement is in the manifest so a
        # reader cannot mistake source-byte-verified fabrication evidence for gate-admitted
        # design-source generation.
        "generation_authority": {
            "authority": "RECORDED_SOURCE_REPLAY",
            "design_source_gate": {
                "status": "NOT_APPLIED",
                "statement": (
                    "This package composes from the project's recorded sources. It is not "
                    "a design-source derivation and cannot carry DESIGN_SOURCE_GENERATION "
                    "authority."
                ),
            },
            "independent_verification": "NOT_VERIFIED",
            "fabrication_readiness": "NOT_READY",
        },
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
    if source_documents is not None:
        # Recorded for BOTH manifests. It states the document identities and hashes this
        # build actually read and matched, with the drawing/set/page lineage each one
        # contributed — not merely a hash string copied from a row.
        manifest["source_documents"] = source_documents
    if source_scope is not None:
        # Additive, and ONLY on a scoped manifest. The unscoped dict above is unchanged
        # byte-for-byte because no key is added to it.
        manifest["scoped_schedule_state"] = scoped_schedule_state
        manifest["project_wide_schedule_state"] = project_wide_schedule.state
        manifest["project_wide_acceptance"] = False
        manifest["schedule_scope"] = _schedule_scope_block(
            source_scope, schedule, project_wide_schedule)
        manifest["schedule_evidence"] = schedule_evidence
        manifest["source_byte_identity"] = source_byte_identity
        manifest["assembly"]["schedule_state_qualifier"] = "SCOPE_LOCAL_ONLY"
    return manifest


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


# ======================================================================================
# SOURCE-SCOPE PLUMBING — additive; every helper is used only when a scope is declared.
# ======================================================================================
def _scope_address(source_scope: Any) -> SourceDocumentAddress | None:
    """A caller may name only a document and page(s); this is the address parser."""
    if source_scope is None:
        return None
    if isinstance(source_scope, SourceDocumentAddress):
        return source_scope
    if isinstance(source_scope, Mapping):
        allowed = {
            "document_id", "page_numbers", "pages", "page_number", "page",
            "drawing_number", "revision", "content_sha256",
        }
        unknown = sorted(set(source_scope) - allowed)
        if unknown:
            raise ShopDrawingPackageRefused(
                SHOP_DRAWING_PACKAGE_SCOPE_FIELD_REFUSED,
                f"the source scope names field(s) {unknown} that a caller may not "
                "supply; identity is resolved from the project's own records. Only a "
                "document id and page(s) select, and drawing number/revision/hash are "
                "assertions checked against the server.",
            )
        pages = source_scope.get("page_numbers", source_scope.get("pages"))
        if pages is None:
            single = source_scope.get("page_number", source_scope.get("page"))
            pages = () if single is None else (single,)
        if isinstance(pages, int) and not isinstance(pages, bool):
            pages = (pages,)
        return SourceDocumentAddress(
            document_id=source_scope.get("document_id"),
            page_numbers=tuple(pages or ()),
            drawing_number=source_scope.get("drawing_number"),
            revision=source_scope.get("revision"),
            content_sha256=source_scope.get("content_sha256"),
        )
    raise TypeError(
        "source_scope must be a SourceDocumentAddress or a mapping with document_id and "
        "page(s); a caller-built identity object is not accepted at this boundary.")


def _scoped_source_documents_block(scope: SourceDocumentScope,
                                   identity: Any) -> dict[str, Any]:
    """The scoped manifest's record of the ONE source document it rests on.

    A MATCH records the recorded and computed hash and page count, plus the drawing/set
    lineage that supplied the pages. UNAVAILABLE records the same identity but no computed
    fields and a NOT_ESTABLISHED claim, so a hash string is never presented as proof that
    the bytes were read.
    """
    matched = identity.status == SOURCE_BYTE_MATCH
    document = {
        "schema": SOURCE_DOCUMENT_IDENTITY_SCHEMA,
        "status": identity.status,
        "document_id": scope.document_id,
        "storage_path": identity.storage_path,
        "lineages": [{
            "drawing_id": scope.drawing_id,
            "drawing_set_id": scope.drawing_set_id,
            "page_numbers": list(scope.page_numbers),
        }],
        "recorded": {
            "content_sha256": identity.recorded_sha256,
            "page_count": identity.recorded_page_count,
            "byte_size": scope.byte_size,
            "sha_algorithm": "sha256",
        },
        "computed": (
            {
                "content_sha256": identity.computed_sha256,
                "page_count": identity.page_count,
                "byte_size": identity.byte_size,
                "sha_algorithm": "sha256",
            }
            if matched else None
        ),
        "page_count_agreement": identity.page_count_agreement,
        "claim": (
            SOURCE_BYTE_CLAIM_MATCH if matched
            else SOURCE_BYTE_CLAIM_NOT_ESTABLISHED),
        "source_authenticity": "SOURCE_AUTHENTICITY_NOT_VERIFIED",
        "seven_ag_verified": False,
        "engineering_approval": "NOT_GRANTED",
        "fabrication_ready": False,
        "statement": identity.statement,
        "non_claims": list(SOURCE_BYTE_NON_CLAIMS),
    }
    return {
        "schema": SOURCE_DOCUMENT_IDENTITY_SCHEMA,
        "status": identity.status,
        "document_count": 1,
        "documents": [document],
        "claim": (
            SOURCE_BYTE_CLAIM_MATCH if matched
            else SOURCE_BYTE_CLAIM_NOT_ESTABLISHED),
        "source_authenticity": "SOURCE_AUTHENTICITY_NOT_VERIFIED",
        "seven_ag_verified": False,
        "engineering_approval": "NOT_GRANTED",
        "fabrication_ready": False,
        "non_claims": list(SOURCE_BYTE_NON_CLAIMS),
    }


def _scope_mapping(scope: SourceDocumentScope,
                   project_schedule: AssemblySchedule) -> dict[str, Any]:
    lines: list[str] = []
    variants = [list(group) for group in project_schedule.spelling_variants]
    if variants:
        lines.append(
            "PROJECT-WIDE SPELLING COLLISIONS: "
            + ", ".join("/".join(group) for group in variants))
    conflicts = []
    for row in project_schedule.untrustworthy:
        details = row.unresolved_conflicts or row.conflicts or ("UNRESOLVED",)
        statements = "; ".join(row.statements) if row.statements else "NO STATEMENTS"
        # A membership conflict is caused by a page that names the mark under ANOTHER
        # assembly; that page is not one of the row's statements, so cite it explicitly.
        if row.contradicting_statements:
            statements += (" | CONTRADICTED BY "
                           + "; ".join(row.contradicting_statements))
        conflicts.append(
            f"{row.mark}: {statements} — {'; '.join(details)} NOT SETTLED")
    if conflicts:
        lines.append("PROJECT-WIDE CONFLICTS: " + "; ".join(conflicts))
    return {
        "document_id": scope.document_id,
        "content_sha256": scope.content_sha256,
        "drawing_id": scope.drawing_id,
        "drawing_set_id": scope.drawing_set_id,
        "drawing_number": scope.drawing_number,
        "revision": scope.revision,
        # The page's revision is a RECORDED MODEL READING. The document row's own
        # server-recorded label is stated separately and is never inferred from it.
        "revision_basis": "PAGE_CAPTURE_RECORDED_READING",
        "document_revision_label": scope.document_revision_label,
        "page_number": scope.page_number,
        "page_numbers": list(scope.page_numbers),
        "page_count": scope.page_count,
        "evidence_fingerprint": scope.evidence_fingerprint,
        "lines": lines,
    }


def _scope_source_references(scope: SourceDocumentScope) -> tuple[str, ...]:
    pages = ", ".join(str(page) for page in scope.page_numbers)
    return (
        f"{scope.document_id}: SERVER-RECORDED SOURCE DOCUMENT; content SHA-256 "
        f"{scope.content_sha256}",
        f"SOURCE PAGE(S): {pages}; drawing {scope.drawing_number}; page revision "
        f"reading {scope.revision} (RECORDED READING, not a verified document revision)",
        (
            "DOCUMENT REVISION LABEL (server-recorded): "
            f"{scope.document_revision_label}"
            if scope.document_revision_label is not None
            else "DOCUMENT REVISION LABEL: NOT RECORDED (no verified revision identity)"
        ),
        "SOURCE-SCOPED: composed only from the page(s) above; this is NOT the "
        "project-wide schedule.",
    )


def _scope_limitations(scope: SourceDocumentScope,
                       project_schedule: AssemblySchedule,
                       source_byte_identity: Any = None) -> list[str]:
    # STAGE 51K4 — the builder refuses before this point unless the source read was a
    # MATCH. This is a defensive statement of that invariant, not a delivered non-match.
    if not (source_byte_identity is not None
            and source_byte_identity.status == SOURCE_BYTE_MATCH):
        raise ShopDrawingPackageRefused(
            SOURCE_DOCUMENT_BYTES_UNAVAILABLE,
            "a source-scoped package reached its limitations without a verified "
            "source-byte MATCH; no package is released.",
        )
    byte_line = (
        "Source-byte identity: the object at the document's recorded storage key "
        "was read once during this build; its SHA-256 matches the server-recorded "
        "document hash and its PDF page count agrees with this scope. This is BYTE "
        "IDENTITY ONLY: not issuer authenticity, authorship, revision correctness, "
        "engineering verification or fabrication readiness.")
    return [
        "SOURCE-SCOPED SCHEDULE: complete only within the declared source page; it is "
        "NOT a project-wide schedule, a project-wide completeness claim, or a release "
        "qualification.",
        f"PROJECT-WIDE SCHEDULE EVIDENCE: {project_schedule.state}; project-wide "
        "acceptance is NOT granted by this package.",
        "No member sheets are included in a source-scoped package; no member is released "
        "by this scope.",
        "No recorded section, identity or membership decision was applied to the scoped "
        "schedule; it states only what the selected source page records.",
        byte_line,
        "Captured marks preserve their recorded spelling; any printed uppercase form is "
        "not an identity decision and is never merged.",
    ]


def _project_wide_conflict_statement(schedule: AssemblySchedule) -> str:
    variants = ", ".join("/".join(group) for group in schedule.spelling_variants) or "none"
    conflicts = "; ".join(
        f"{row.mark}: " + "; ".join(
            row.unresolved_conflicts or row.conflicts or ("UNRESOLVED",))
        for row in schedule.untrustworthy
    ) or "none"
    return (
        f"the project-wide schedule is {schedule.state} across {len(schedule.rows)} "
        f"row(s); spelling collisions: {variants}; unresolved conflicts: {conflicts}. "
        "This source scope does not settle them."
    )


def _schedule_scope_block(source_scope: Mapping[str, Any],
                          scoped_schedule: AssemblySchedule,
                          project_schedule: AssemblySchedule) -> dict[str, Any]:
    scoped_total = sum(
        row.quantity for row in scoped_schedule.rows
        if isinstance(row.quantity, int) and not isinstance(row.quantity, bool)
    )
    return {
        "declared": True,
        "schema": SCHEDULE_SCOPE_SCHEMA,
        "source": {
            "document_id": source_scope["document_id"],
            "content_sha256": source_scope["content_sha256"],
            "sha_algorithm": "sha256",
            "drawing_id": source_scope["drawing_id"],
            "drawing_set_id": source_scope["drawing_set_id"],
            "drawing_number": source_scope["drawing_number"],
            "revision": source_scope["revision"],
            "revision_basis": source_scope.get(
                "revision_basis", "PAGE_CAPTURE_RECORDED_READING"),
            "document_revision_label": source_scope.get(
                "document_revision_label"),
            "page_number": source_scope["page_number"],
            "page_numbers": list(source_scope["page_numbers"]),
            "page_count": source_scope["page_count"],
            "evidence_fingerprint": source_scope["evidence_fingerprint"],
        },
        "scoped_schedule_state": scoped_schedule.state,
        "scoped_rows": [row.mark for row in scoped_schedule.rows],
        "scoped_total_occurrences": scoped_total,
        "decisions_applied": [],
        "scope_statement": (
            "SCHEDULE COMPLETENESS IS SCOPE-LOCAL. This schedule is complete only for "
            f"the rows stated by document {source_scope['document_id']}, drawing "
            f"{source_scope['drawing_number']}, revision {source_scope['revision']}, "
            f"page {source_scope['page_number']} (content SHA-256 "
            f"{source_scope['content_sha256']}). It is NOT a project-wide schedule, NOT "
            "a project-wide completeness claim, and NOT a release qualification."
        ),
        "project_wide": {
            "schedule_state": project_schedule.state,
            "row_count": len(project_schedule.rows),
            "row_marks": [row.mark for row in project_schedule.rows],
            "spelling_variants": [
                list(group) for group in project_schedule.spelling_variants],
            "conflicts": [
                {
                    "mark": row.mark,
                    "quantity": row.quantity,
                    "conflicts": list(row.conflicts),
                    "unresolved_conflicts": list(row.unresolved_conflicts),
                    "statements": list(row.statements),
                    "contradicting_statements": list(row.contradicting_statements),
                }
                for row in project_schedule.untrustworthy
            ],
            "project_wide_acceptance": False,
            "statement": (
                f"The project-wide schedule is {project_schedule.state}. Rows outside the "
                "declared source scope are not stated by the scoped schedule and are not "
                "accepted by this package."
            ),
        },
        "status_flags": {
            "scope_local_only": True,
            "project_wide_acceptance": False,
            "release_qualified": False,
            "seven_ag_verified": False,
            "engineering_verification_performed": False,
            "fabrication_ready": False,
            "limitation_completeness": "NOT_CLAIMED",
        },
    }


# ======================================================================================
# A007 COMPONENT-DRAWING DELIVERY — ONE source-scoped envelope sheet, never a package.
#
# The four source-stated A007 plate rows PL013/PL022/PL026/PL027 already have verified
# envelope builders (app.cad_engine.a007_pl013_component and
# app.cad_engine.a007_plate_components).  This composition makes ONE of them retrievable
# through the real application without touching either shop-drawing package:
#
#     server-resolved ASSY document/page identity
#         -> source-byte identity (read once; MATCH or an explicit non-match)
#         -> the module's own envelope solid + component-detail PDF
#         -> the existing single-part identity checker (text presence only)
#         -> one component manifest + deterministic ZIP
#
# PL038 is REFUSED before any solid or title-block quantity exists: its quantity is not
# settled (A007 p7 says 2; the two component sheets say 1 + 1).  Unknown marks are not
# drawn.  A mark is not globally unique, so the project's OWN project-wide schedule must
# contain exactly one trustworthy row for it, and that row must agree with the module.
# ======================================================================================
COMPONENT_DRAWING_SCHEMA = "steelspec-production-component-drawing-1"
COMPONENT_DRAWING_STATUS_INCOMPLETE = "INCOMPLETE"
#: The ONLY verification claim this artifact makes. It is text presence, not geometry.
COMPONENT_DRAWING_VERIFICATION_IDENTITY_TEXT_PRESENT = "IDENTITY_TEXT_PRESENT"
COMPONENT_DRAWING_ASSEMBLY = "A007"

COMPONENT_DRAWING_MARK_NOT_STATED = "COMPONENT_DRAWING_MARK_NOT_STATED"
COMPONENT_DRAWING_QUANTITY_CONFLICT = "COMPONENT_DRAWING_QUANTITY_CONFLICT"
COMPONENT_DRAWING_SOURCE_IDENTITY_MISMATCH = "COMPONENT_DRAWING_SOURCE_IDENTITY_MISMATCH"
COMPONENT_DRAWING_ROW_MISMATCH = "COMPONENT_DRAWING_ROW_MISMATCH"
COMPONENT_DRAWING_VERIFICATION_FAILED = "COMPONENT_DRAWING_VERIFICATION_FAILED"
COMPONENT_DRAWING_SCOPE_FIELD_REFUSED = "COMPONENT_DRAWING_SCOPE_FIELD_REFUSED"
COMPONENT_DRAWING_SCOPE_REQUIRED = "COMPONENT_DRAWING_SCOPE_REQUIRED"
COMPONENT_DRAWING_PAGE_REFUSED = "COMPONENT_DRAWING_PAGE_REFUSED"

COMPONENT_DRAWING_STATUS_STATEMENT = (
    "COMPONENT-LEVEL ENVELOPE DEMONSTRATOR — INCOMPLETE, NOT AN APPROVED FABRICATION "
    "DRAWING, NOT FABRICATION-READY. Holes are not drawn and omitted features are not "
    "asserted absent. No dimensional, geometric or engineering verification was performed."
)

#: Text that must appear on every delivered component sheet. These are the module's OWN
#: disclosures, re-checked on the delivered bytes rather than trusted from the module.
_COMPONENT_REQUIRED_TEXT = (
    "HOLE EVIDENCE NOT ESTABLISHED — HOLES NOT DRAWN; OMITTED FEATURES ARE NOT "
    "ABSENT FEATURES.",
    "NOT RECONCILED; NO DIAMETER CHOSEN.",
    "NOT AN APPROVED FABRICATION DRAWING",
    "weld, contact or 3D placement is claimed",
    "ENGINEERING APPROVAL AND FABRICATION READINESS ARE NOT GRANTED",
    "PL038 QTY 2 vs 1+1",
    "NOT SETTLED",
)
#: Claims a component demonstrator must never make — on the sheet or in its manifest.
_COMPONENT_FORBIDDEN_TEXT = (
    "HOLES:", "PATTERN:", "Ø", "REVIEWED NO_HOLES",
    "PACKAGE STATUS READY", "7AG VERIFIED", "ENGINEERING APPROVED",
    "FABRICATION READY", "SOURCE BYTES AUTHENTICATED",
)


class ComponentDrawingBundleRefused(ValueError):
    """A component drawing the delivery composition will not produce, by its own code."""

    def __init__(self, code: str, statement: str) -> None:
        super().__init__(statement)
        self.code = code
        self.statement = statement


@dataclasses.dataclass(frozen=True)
class ComponentDrawingBundle:
    status: str
    project_id: str
    project_id_label: str
    mark: str
    section: str
    length_mm: float
    quantity: int
    artifacts: tuple[PackageArtifact, ...]
    manifest: Mapping[str, Any]
    manifest_bytes: bytes
    zip_bytes: bytes
    zip_filename: str
    source_byte_identity: Mapping[str, Any]
    output_dir: Path


def _component_definition(mark: str) -> tuple[str, dict[str, Any]]:
    """The verified module row for one canonical mark, or a refusal.

    A caller's spelling never becomes the identity: the module row is the server's own
    source-stated values. PL038 is denied HERE, before any solid, renderer call or
    manifest entry, because no quantity is settled for it.
    """
    from app.cad_engine import a007_plate_components, a007_pl013_component

    canonical = mark.strip().upper() if isinstance(mark, str) else ""
    if canonical == a007_plate_components.PL038_MARK:
        raise ComponentDrawingBundleRefused(
            COMPONENT_DRAWING_QUANTITY_CONFLICT,
            a007_plate_components.PL038_REFUSAL,
        )
    if canonical == a007_pl013_component.MARK:
        return canonical, {
            "section": a007_pl013_component.SECTION,
            "length_mm": float(a007_pl013_component.LENGTH_MM),
            "quantity": int(a007_pl013_component.QUANTITY),
            "grade": a007_pl013_component.MATERIAL,
            "width_mm": float(a007_pl013_component.WIDTH_MM),
            "thickness_mm": float(a007_pl013_component.THICKNESS_MM),
            "notes": (
                a007_pl013_component.NOTE_HOLES,
                a007_pl013_component.NOTE_CONFLICT,
            ),
            "refs": a007_pl013_component.source_refs(),
            "disclaimer": a007_pl013_component.DISCLAIMER,
            "project_wide_note": a007_pl013_component.EXTRA_INFO[-1],
        }
    if canonical in a007_plate_components.A007_PLATE_ROWS:
        row = a007_plate_components.A007_PLATE_ROWS[canonical]
        width, thickness, _family = a007_plate_components.parse_flat_section(
            row.section)
        return canonical, {
            "section": row.section,
            "length_mm": float(row.length_mm),
            "quantity": int(row.quantity),
            "grade": row.grade,
            "width_mm": float(width),
            "thickness_mm": float(thickness),
            "notes": (
                a007_plate_components.NOTE_HOLES,
                a007_plate_components.note_conflict(row),
            ),
            "refs": a007_plate_components.source_refs(canonical),
            "disclaimer": a007_plate_components.DISCLAIMER,
            "project_wide_note": a007_plate_components.PROJECT_WIDE_CONFLICT_NOTE,
        }
    known = ", ".join((
        a007_pl013_component.MARK,
        *sorted(a007_plate_components.A007_PLATE_ROWS),
        a007_plate_components.PL038_MARK,
    ))
    raise ComponentDrawingBundleRefused(
        COMPONENT_DRAWING_MARK_NOT_STATED,
        f"mark {mark!r} is not one of the verified A007 plate rows ({known}); no "
        "component drawing is produced for a mark the server cannot state.",
    )


def _component_pdf_text(pdf_bytes: bytes) -> str:
    import io

    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(pdf_bytes))
    return " ".join(
        " ".join((page.extract_text() or "").split()) for page in reader.pages)


def _component_refused(pdf_path: Path, code: str, statement: str) -> None:
    """Discard a rendered-but-rejected component sheet, then refuse.

    STAGE 51K4 — the artifact is written only after every identity and disclosure check
    passes; a rejected render leaves no file at the delivered name.
    """
    pdf_path.unlink(missing_ok=True)
    raise ComponentDrawingBundleRefused(code, statement)


def build_component_drawing_bundle(
    project_id: str,
    mark: str,
    *,
    document_id: str,
    page_number: int,
    output_dir: str | Path | None = None,
    project_id_label: str | None = None,
    repository: Any = None,
    source_reader: Any = None,
    date: datetime.date = PILOT_DATE,
) -> ComponentDrawingBundle:
    """One verified A007 envelope component, scoped to ONE project source page, or refuse.

    The caller names a MARK, a DOCUMENT and a PAGE. Nothing else is a selector: the
    document's content hash, drawing number, revision and page count are resolved from the
    project's own records, and the resolved scope must equal the verified A007 source
    identity pinned by the component modules. A caller cannot supply a hash as proof.

    SOURCE-BYTE POLICY (Stage 51K4). A component drawing is fabrication-related output, so
    only a source-byte MATCH may produce one. An unavailable read refuses before the
    artifact exists; a renderer or verification failure removes the partial sheet. There is
    no delivered `UNAVAILABLE` component artifact.
    """
    if not isinstance(project_id, str) or not project_id.strip():
        raise ComponentDrawingBundleRefused(
            SHOP_DRAWING_PACKAGE_PROJECT_REQUIRED,
            "the component drawing requires a project id; none was supplied.",
        )
    if not isinstance(document_id, str) or not document_id.strip():
        raise ComponentDrawingBundleRefused(
            COMPONENT_DRAWING_SCOPE_REQUIRED,
            "a component drawing requires the project document it is scoped to; the "
            "document is never inferred and a hash is never accepted as identity.",
        )
    if (isinstance(page_number, bool) or not isinstance(page_number, int)
            or page_number < 1):
        raise ComponentDrawingBundleRefused(
            SOURCE_SCOPE_PAGE_INVALID,
            "the scoped page must be a positive integer.",
        )

    from app.cad_engine import a007_plate_components, a007_pl013_component
    from app.cad_engine.drawing_dispatch import SinglePartArtifactExpectation
    from app.cad_engine.drawing_output_verification import (
        CHECK_PASSED,
        _single_part_identity_check,
    )
    from app.cad_engine.source_byte_identity import (
        validate_source_byte_identity_block,
    )
    from app.drawing_generator.interface import source_references_from_refs

    canonical, definition = _component_definition(mark)
    if page_number != a007_pl013_component.SOURCE_PAGE:
        raise ComponentDrawingBundleRefused(
            COMPONENT_DRAWING_PAGE_REFUSED,
            f"page {page_number} is not the verified A007 source page "
            f"({a007_pl013_component.SOURCE_PAGE}); the component sheet cites that page "
            "and a different page is never substituted.",
        )

    store = repository if repository is not None else default_repository()
    address = SourceDocumentAddress(
        document_id=document_id.strip(), page_numbers=(page_number,))
    try:
        scope = resolve_source_document_scope(
            project_id, address,
            assembly_reference=COMPONENT_DRAWING_ASSEMBLY,
            repository=store,
        )
    except ScheduleScopeRefused as refused:
        raise ComponentDrawingBundleRefused(
            refused.code, refused.statement) from None

    # The scope is the SERVER's record. It must be the verified A007 source the modules
    # cite — not merely "some recorded page that resolved".
    if (scope.content_sha256 != a007_pl013_component.ASSY_PDF_SHA256
            or scope.drawing_number.strip().upper()
            != a007_pl013_component.SOURCE_DRAWING_NUMBER.strip().upper()
            or str(scope.revision).strip() != a007_pl013_component.SOURCE_REVISION
            or scope.page_number != a007_pl013_component.SOURCE_PAGE):
        raise ComponentDrawingBundleRefused(
            COMPONENT_DRAWING_SOURCE_IDENTITY_MISMATCH,
            "the project's resolved source scope is not the verified A007 source "
            f"(expected drawing {a007_pl013_component.SOURCE_DRAWING_NUMBER} revision "
            f"{a007_pl013_component.SOURCE_REVISION} page "
            f"{a007_pl013_component.SOURCE_PAGE}, content SHA-256 "
            f"{a007_pl013_component.ASSY_PDF_SHA256}; got drawing "
            f"{scope.drawing_number!r} revision {scope.revision!r} page "
            f"{scope.page_number} content SHA-256 {scope.content_sha256!r}); no sheet is "
            "drawn from a substituted identity.",
        )

    # A mark is not globally unique. The project's OWN project-wide schedule (every
    # recorded document, not the selected page alone) must state exactly one trustworthy
    # row for it, and that row must agree with the module's source-stated values.
    project_schedule = assembly_schedule_for_project(
        project_id,
        COMPONENT_DRAWING_ASSEMBLY,
        repository=store,
        section_properties_for=None,
        grade=None,
        decisions=default_decisions_for_project(project_id),
    )
    matches = [
        row for row in project_schedule.rows
        if isinstance(row.mark, str)
        and row.mark.strip().casefold() == canonical.casefold()
    ]
    if len(matches) != 1:
        raise ComponentDrawingBundleRefused(
            COMPONENT_DRAWING_ROW_MISMATCH,
            f"the project's recorded schedule states {len(matches)} row(s) for mark "
            f"{canonical}; exactly one trustworthy row is required and none is chosen "
            "here.",
        )
    settled = matches[0]
    if not settled.trustworthy:
        raise ComponentDrawingBundleRefused(
            COMPONENT_DRAWING_ROW_MISMATCH,
            f"the project's recorded row for {canonical} is not trustworthy"
            + (f" ({'; '.join(settled.unresolved_conflicts)})"
               if settled.unresolved_conflicts else "")
            + "; no component drawing is produced from an unsettled row.",
        )
    row_section = settled.approved_section or settled.section
    if _normalised(row_section) != _normalised(definition["section"]):
        raise ComponentDrawingBundleRefused(
            COMPONENT_DRAWING_ROW_MISMATCH,
            f"the project's recorded section for {canonical} ({row_section!r}) is not "
            f"the module's source-stated {definition['section']!r}; no sheet is drawn.",
        )
    if (settled.length_mm is None
            or float(settled.length_mm) != definition["length_mm"]):
        raise ComponentDrawingBundleRefused(
            COMPONENT_DRAWING_ROW_MISMATCH,
            f"the project's recorded length for {canonical} ({settled.length_mm!r}) is "
            f"not the module's source-stated {definition['length_mm']:g} mm; no sheet is "
            "drawn.",
        )
    if settled.quantity != definition["quantity"]:
        raise ComponentDrawingBundleRefused(
            COMPONENT_DRAWING_ROW_MISMATCH,
            f"the project's recorded quantity for {canonical} ({settled.quantity!r}) is "
            f"not the module's source-stated {definition['quantity']}; no quantity is "
            "reconciled or substituted.",
        )

    # The last evidence read before any output. A component drawing is fabrication-related
    # output, so only a MATCH may produce one: an unavailable source-object read is a
    # REFUSAL before output_dir is created, never a delivered artifact carrying a blocker.
    try:
        assert_source_scope_current(project_id, scope, repository=store)
    except ScheduleScopeRefused as refused:
        raise ComponentDrawingBundleRefused(
            refused.code, refused.statement) from None
    source_byte_identity = check_source_byte_identity(
        scope,
        reader=(source_reader if source_reader is not None
                else default_source_reader),
    )
    if source_byte_identity.status != SOURCE_BYTE_MATCH:
        raise ComponentDrawingBundleRefused(
            source_byte_identity.refusal_code
            or SOURCE_DOCUMENT_BYTES_UNAVAILABLE,
            source_byte_identity.statement,
        )
    identity_block = source_byte_identity.manifest_block()
    valid_block, block_errors = validate_source_byte_identity_block(identity_block)
    if not valid_block:
        raise ComponentDrawingBundleRefused(
            COMPONENT_DRAWING_VERIFICATION_FAILED,
            "the source-byte identity block did not validate ("
            + "; ".join(block_errors) + "); no component artifact is released.",
        )

    output_dir = Path(output_dir) if output_dir is not None else Path(
        tempfile.mkdtemp(prefix="steelspec-component-drawing-")
    )
    output_dir.mkdir(parents=True, exist_ok=True)
    pdf_filename = f"{canonical}-component.pdf"
    pdf_path = output_dir / pdf_filename

    try:
        if canonical == a007_pl013_component.MARK:
            artifact = a007_pl013_component.render_component(pdf_path, date=date)
        else:
            artifact = a007_plate_components.render_component(
                canonical, pdf_path, date=date)
    except BaseException:
        _discard([pdf_path])
        raise

    # The module's OWN record must describe the module's source row, and the file's
    # bytes must be the bytes the module hashed. A swapped or substituted artifact is a
    # server fault, never a delivery.
    if (artifact.mark != canonical
            or _normalised(artifact.section) != _normalised(definition["section"])
            or float(artifact.length_mm) != definition["length_mm"]
            or int(artifact.quantity) != definition["quantity"]
            or float(artifact.width_mm) != definition["width_mm"]
            or float(artifact.thickness_mm) != definition["thickness_mm"]
            or artifact.source_document_sha256 != a007_pl013_component.ASSY_PDF_SHA256):
        _component_refused(
            pdf_path,
            COMPONENT_DRAWING_SOURCE_IDENTITY_MISMATCH,
            "the generated artifact's own identity record does not match the verified "
            "A007 module row; no artifact is released.",
        )
    pdf_bytes = pdf_path.read_bytes()
    artifact_sha256 = _sha256(pdf_bytes)
    if artifact_sha256 != artifact.sha256:
        _component_refused(
            pdf_path,
            COMPONENT_DRAWING_VERIFICATION_FAILED,
            "the delivered bytes do not hash to the artifact's recorded SHA-256; no "
            "artifact is released.",
        )

    expectation = SinglePartArtifactExpectation(
        path=pdf_path,
        piece_mark=canonical,
        section=definition["section"],
        length_mm=definition["length_mm"],
        quantity=definition["quantity"],
        plate_detail_required=True,
        plate_dimensions_mm=(
            definition["width_mm"],
            definition["length_mm"],
            definition["thickness_mm"],
        ),
        plate_holes_not_stated=True,
        plate_incomplete_notes=definition["notes"],
        source_references=source_references_from_refs(definition["refs"]),
        source_document_sha256=a007_pl013_component.ASSY_PDF_SHA256,
    )
    check = _single_part_identity_check(pdf_path, expectation)
    if check.status != CHECK_PASSED:
        _component_refused(
            pdf_path,
            COMPONENT_DRAWING_VERIFICATION_FAILED,
            f"the component sheet did not pass the existing single-part identity check "
            f"({check.detail}); no artifact is released.",
        )

    # Re-read the DELIVERED text and require the disclosures themselves, not merely that
    # the checker was given note strings. This also refuses any hole/pattern or release
    # claim that must never appear on an incomplete envelope sheet.
    text = _component_pdf_text(pdf_bytes)
    missing = [fragment for fragment in _COMPONENT_REQUIRED_TEXT
               if fragment not in text]
    forbidden = [fragment for fragment in _COMPONENT_FORBIDDEN_TEXT
                 if fragment in text]
    if missing or forbidden:
        _component_refused(
            pdf_path,
            COMPONENT_DRAWING_VERIFICATION_FAILED,
            "the delivered component sheet does not carry its required disclosures"
            + (f" (missing: {missing})" if missing else "")
            + (f" (forbidden: {forbidden})" if forbidden else "")
            + "; no artifact is released.",
        )

    limitations = [
        COMPONENT_DRAWING_STATUS_STATEMENT,
        "The source states the envelope only: no hole, cut, chamfer, bend, datum, "
        "placement, contact face or weld is established.",
        "The 22 mm (A007 p7) and 14 mm (component sheet) hole notes are NOT reconciled; "
        "no diameter is chosen and no hole is drawn.",
        "The artifact was checked for identity and disclosure TEXT PRESENCE only; no "
        "dimension, geometry or engineering correctness was measured.",
        "Source byte identity: " + source_byte_identity.statement,
        "Engineering approval and fabrication readiness are NOT granted; project-wide "
        "acceptance is NOT granted.",
    ]
    blocked_items: list[dict[str, Any]] = [
        {
            "code": "HOLES_NOT_ESTABLISHED",
            "detail": definition["notes"][0],
        },
        {
            "code": "HOLE_NOTE_CONFLICT",
            "detail": definition["notes"][1],
        },
        {
            "code": ENGINEERING_VERIFICATION_NOT_PERFORMED,
            "detail": "no engineering or dimensional verification was performed; the "
                      "existing single-part check proves identity-text presence only.",
        },
        {
            "code": FABRICATION_READY_NOT_CLAIMED,
            "detail": "incomplete component demonstrator — never READY and never "
                      "fabrication-ready.",
        },
        {
            "code": "PROJECT_WIDE_ACCEPTANCE_NOT_GRANTED",
            "detail": "this artifact releases nothing outside the named source page.",
        },
    ]
    blocked_items.sort(key=lambda item: item["code"])

    manifest: dict[str, Any] = {
        "schema": COMPONENT_DRAWING_SCHEMA,
        "status": COMPONENT_DRAWING_STATUS_INCOMPLETE,
        "status_meaning": COMPONENT_DRAWING_STATUS_STATEMENT,
        "project_id": project_id,
        "project_id_label": project_id_label or project_id,
        "assembly_reference": COMPONENT_DRAWING_ASSEMBLY,
        "component": {
            "mark": canonical,
            "section": definition["section"],
            "grade": definition["grade"],
            "length_mm": definition["length_mm"],
            "quantity": definition["quantity"],
            "width_mm": definition["width_mm"],
            "thickness_mm": definition["thickness_mm"],
            "drawing_number": f"{COMPONENT_DRAWING_ASSEMBLY}-{canonical}",
            "revision": "A",
        },
        "source": {
            "document_id": scope.document_id,
            "content_sha256": scope.content_sha256,
            "sha_algorithm": "sha256",
            "drawing_id": scope.drawing_id,
            "drawing_set_id": scope.drawing_set_id,
            "drawing_number": scope.drawing_number,
            "revision": scope.revision,
            "page_number": scope.page_number,
            "page_numbers": list(scope.page_numbers),
            "page_count": scope.page_count,
            "selected_drawing_id": scope.selected_drawing_id,
            "evidence_fingerprint": scope.evidence_fingerprint,
        },
        "project_wide": {
            "assembly_reference": COMPONENT_DRAWING_ASSEMBLY,
            "state": project_schedule.state,
            "acceptance": False,
            "sheet_disclosure": definition["project_wide_note"],
            "note": "The sheet prints the verified A007 package-wide conflict "
                    "disclosure. The project's composed state at delivery is recorded "
                    "separately; this artifact releases nothing project-wide.",
        },
        "source_byte_identity": identity_block,
        "artifacts": [
            {
                "filename": pdf_filename,
                "artifact_kind": "SINGLE_PART",
                "mark": canonical,
                "sha256": artifact_sha256,
            },
        ],
        "verification": {
            "status": COMPONENT_DRAWING_VERIFICATION_IDENTITY_TEXT_PRESENT,
            "geometry_verified": False,
            "dimensional_verification": "NOT_PERFORMED",
            "engineering_verified": False,
            "artifact_sha256_matches_delivered_bytes": True,
            "checks": [
                {"code": check.code, "status": check.status},
            ],
            "statement": "Identity and disclosure text presence only; no dimension, "
                         "geometry or engineering correctness was verified.",
        },
        "incomplete": {
            "holes_drawn": False,
            "hole_diameter_chosen": False,
            "notes": list(definition["notes"]),
            "omitted_features_are_not_absent_features": True,
            "disclaimer": definition["disclaimer"],
        },
        "blocked_items": blocked_items,
        "limitations": limitations,
        "status_flags": {
            "complete": False,
            "geometry_verified": False,
            "seven_ag_verified": False,
            "source_authenticity": "SOURCE_AUTHENTICITY_NOT_VERIFIED",
            "engineering_approved": False,
            "fabrication_ready": False,
            "project_wide_acceptance": False,
        },
        "engineering_approved": False,
        "fabrication_ready": False,
    }
    manifest_bytes = (
        json.dumps(manifest, indent=2, sort_keys=True) + "\n"
    ).encode("utf-8")

    manifest_filename = f"{canonical}-component-manifest.json"
    zip_bytes = _deterministic_zip([
        (pdf_filename, pdf_bytes),
        (manifest_filename, manifest_bytes),
    ])
    return ComponentDrawingBundle(
        status=COMPONENT_DRAWING_STATUS_INCOMPLETE,
        project_id=project_id,
        project_id_label=manifest["project_id_label"],
        mark=canonical,
        section=definition["section"],
        length_mm=definition["length_mm"],
        quantity=definition["quantity"],
        artifacts=(PackageArtifact(
            filename=pdf_filename,
            sha256=artifact_sha256,
            artifact_kind="SINGLE_PART",
            mark=canonical,
        ),),
        manifest=manifest,
        manifest_bytes=manifest_bytes,
        zip_bytes=zip_bytes,
        zip_filename=f"{canonical}-component.zip",
        source_byte_identity=identity_block,
        output_dir=output_dir,
    )
