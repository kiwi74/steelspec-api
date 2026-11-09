"""A006 PILOT REVIEW PACKAGE — the first fabricator-reviewable pilot artifact.

WHAT THIS IS
============
A small, explicit package around an already-composed `AssemblySchedule`:
one standalone schedule PDF, the member sheets the OFFLINE catalogue can actually support,
and a deterministic JSON register of what was included and what is blocked.

It is deliberately SEPARATE from the READY fabrication-package contract
(`app.cad_engine.fabrication_package`). Its status is `PILOT` or `INCOMPLETE`; it has no
`READY` member, no fabrication-readiness claim, and it never runs 7AG/7AQ/7AR. The pilot says,
in its sheet and its manifest, that no engineering or dimensional verification was performed.

WHAT IT DOES NOT DO
===================
  * It invents no section, length, quantity, grade, weight, decision or source.
  * It does not create placeholder drawings for unsupported marks. A member sheet is generated
    only when the caller supplies a section matcher that resolves the mark's section and the
    existing geometry/drawing path accepts it; otherwise the mark is an explicit blocked item.
  * It does not generate A006 connection drawings. The source's A006 connections are welded
    sub-connections; the current CAD path supports only a reviewed END_PLATE connection with a
    plate and holes. The original FABS sheets are cited as evidence, never copied in as if
    they were generated artifacts.
  * It never presents a bare project ID. The known offline fixture ID is labelled by this
    module; any other project ID must arrive with its own explicit, verified label.
  * STAGE 51K4 — it reads no source-document bytes and makes NO source-byte identity
    claim. Its manifest carries an explicit `source_identity` block with status
    `NOT_VERIFIED`, `basis = DIAGNOSTIC_PILOT_REPLAYED_SCHEDULE` and
    `production_package = false`. This is a segregated diagnostic artifact, never the
    production shop-drawing package (which refuses unless every contributing document's
    bytes hash to its recorded identity).
"""
from __future__ import annotations

import dataclasses
import datetime
import hashlib
import json
import re
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import reportlab.rl_config as _rl_config

from app.cad_engine.a006_source_registry import (
    GENERATION_AUTHORITIES,
    GENERATION_AUTHORITY_DESIGN_SOURCE,
    GENERATION_AUTHORITY_RECORDED_SOURCE_REPLAY,
)
from app.cad_engine.assembly import PlacedMember
from app.cad_engine.assembly_schedule import AssemblySchedule
from app.cad_engine.errors import GeometryValidationError
from app.cad_engine.interface import generate_geometry
from app.cad_engine.placement import MemberPlacement, place_member_geometry
from app.cad_engine.real_member_adapter import real_member_to_validated_member
from app.drawing_generator.assembly_schedule_sheet import build_assembly_schedule_pdf
from app.drawing_generator.errors import DrawingValidationError
from app.drawing_generator.interface import generate_placed_member_fabrication_drawing_pdf

__all__ = [
    "PILOT_STATUS", "PILOT_STATUS_INCOMPLETE", "PILOT_STATUS_REVIEWABLE", "PILOT_STATUSES",
    "PILOT_SCHEMA", "PILOT_DATE", "PILOT_SCOPE_STATEMENT", "PILOT_REVIEW_MARKING",
    "OFFLINE_FIXTURE_PROJECT_IDS", "OFFLINE_FIXTURE_PROJECT_LABEL",
    "SourceReference", "PilotArtifact", "PilotDecision", "PilotBlockedItem",
    "PilotReviewPackage", "build_a006_pilot_package",
]

#: The pilot's own status vocabulary. `READY` is deliberately absent — this module has no
#: fabrication-readiness status and cannot return one.
PILOT_STATUS = "PILOT"
PILOT_STATUS_INCOMPLETE = "INCOMPLETE"
PILOT_STATUS_REVIEWABLE = "REVIEWABLE"
PILOT_STATUSES = (PILOT_STATUS, PILOT_STATUS_INCOMPLETE, PILOT_STATUS_REVIEWABLE)

PILOT_SCHEMA = "steelspec-a006-pilot-review-1"
#: The source drawings' issue date (30/04/18) is used as the fixed drawing date, never "today".
PILOT_DATE = datetime.date(2018, 4, 30)
#: The banner carried by EVERY generated member sheet, so the warning survives individual
#: distribution rather than living only on the schedule/manifest.
PILOT_REVIEW_MARKING = "PILOT REVIEW — NOT FOR CONSTRUCTION"

#: Project IDs known to belong to the OFFLINE fixture corpus. They are ALWAYS presented with
#: the fixture label below; the bare ID is never presented as if it were a production project.
#: Any other project ID must arrive with its own explicit label, or the build refuses.
OFFLINE_FIXTURE_PROJECT_IDS = frozenset({"proj-7lq"})
OFFLINE_FIXTURE_PROJECT_LABEL = "OFFLINE FIXTURE PROJECT ID"

PILOT_SCOPE_STATEMENT = (
    "PILOT REVIEW ARTIFACT — NOT A FABRICATION-READY PACKAGE. It contains a source-backed "
    "assembly schedule, supported member sheets and an explicit register of blocked items. "
    "No engineering or dimensional verification was performed; 7AG identity/integrity checks "
    "and 7AQ/7AR acceptance/packaging are not applied."
)

_SAFE = re.compile(r"[^A-Za-z0-9._-]+")


@dataclasses.dataclass(frozen=True)
class SourceReference:
    """One source drawing/page/revision and the role it plays in the pilot."""
    drawing_id: str
    page: int
    revision: str
    role: str

    def as_text(self) -> str:
        return f"{self.drawing_id} page {self.page} revision {self.revision} — {self.role}"


@dataclasses.dataclass(frozen=True)
class PilotArtifact:
    path: Path
    sha256: str
    artifact_kind: str
    mark: str | None = None


@dataclasses.dataclass(frozen=True)
class PilotDecision:
    field: str
    captured: tuple[str, ...]
    approved: str
    provenance: str
    #: The row's OWN statements about this assembly, cited as drawing/page. It is never the
    #: package's whole source list: a page that states another assembly is not support for
    #: this decision.
    source: str
    #: Pages that name this mark under a DIFFERENT assembly. They are the reason a captured
    #: statement conflicts, and they are reported as a contradiction — never as support.
    contradictions: tuple[str, ...] = ()


@dataclasses.dataclass(frozen=True)
class PilotBlockedItem:
    code: str
    detail: str
    mark: str | None = None


@dataclasses.dataclass(frozen=True)
class PilotReviewPackage:
    status: str
    schedule_state: str
    project_id: str | None
    project_id_label: str | None
    assembly_reference: str
    artifacts: tuple[PilotArtifact, ...]
    source_references: tuple[SourceReference, ...]
    decisions: tuple[PilotDecision, ...]
    schedule_rows: tuple[Any, ...]
    blocked_items: tuple[PilotBlockedItem, ...]
    missing_catalogue_sections: tuple[tuple[str, str], ...]
    limitations: tuple[str, ...]
    manifest: tuple[tuple[str, Any], ...]
    manifest_path: Path
    output_dir: Path
    #: The authority this package was built under. The default is the recorded-source
    #: replay: a diagnostic composition from whatever the project recorded, which is NOT a
    #: design-source derivation. `DESIGN_SOURCE_GENERATION` requires a gated
    #: `DesignSourceGeneration`, and that is the only way this builder will state it.
    source_authority: str = GENERATION_AUTHORITY_RECORDED_SOURCE_REPLAY
    design_generation: Any = None


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _safe_mark(mark: str) -> str:
    value = _SAFE.sub("_", mark).strip("_")
    return value or "member"


#: A schedule statement's opening citation: `drawing 'A006' page 6: ...`.
_CITED_DRAWING_PAGE = re.compile(r"drawing '([^']*)' page (\d+):")


def _citation_label(statement: str) -> str:
    """`drawing 'A006' page 6: ...` -> `A006 p6`; anything else is kept VERBATIM.

    The label is derived from the statement the schedule already produced, so a decision cites
    exactly the pages that made the row's statements — not a caller's summary of them.
    """
    match = _CITED_DRAWING_PAGE.match(statement)
    return f"{match.group(1)} p{match.group(2)}" if match else statement


def _row_source(row: Any) -> str:
    """The row's OWN statements about this assembly, as drawing/page citations.

    A decision is attributed ONLY to what the row says about THIS assembly. A page naming the
    mark under another assembly is not support for the decision; it is reported separately by
    `_row_contradictions` and never folded into this text.
    """
    labels: list[str] = []
    for statement in row.statements:
        label = _citation_label(statement)
        if label not in labels:
            labels.append(label)
    return "; ".join(labels) if labels else "NO STATEMENT ABOUT THIS ASSEMBLY CITED"


def _row_contradictions(row: Any) -> tuple[str, ...]:
    """The drawing/page labels of statements placing this mark in ANOTHER assembly."""
    labels: list[str] = []
    for statement in row.contradicting_statements:
        label = _citation_label(statement)
        if label not in labels:
            labels.append(label)
    return tuple(labels)


def _decisions(schedule: AssemblySchedule) -> tuple[PilotDecision, ...]:
    decisions: list[PilotDecision] = []
    for row in schedule.rows:
        source = _row_source(row)
        contradictions = _row_contradictions(row)
        if row.approved_section is not None:
            decisions.append(PilotDecision(
                field=f"{row.mark} section",
                captured=(str(row.section),),
                approved=str(row.approved_section),
                provenance=str(row.section_provenance or "NO PROVENANCE"),
                source=source,
                contradictions=contradictions,
            ))
        if row.approved_membership is not None:
            decisions.append(PilotDecision(
                field=f"{row.mark} assembly membership",
                captured=tuple(str(value) for value in row.stated_assemblies),
                approved=str(row.approved_membership),
                provenance=str(row.membership_provenance or "NO PROVENANCE"),
                source=source,
                contradictions=contradictions,
            ))
        if row.identity_provenance is not None and row.drawing_tokens:
            decisions.append(PilotDecision(
                field=f"{row.mark} mark identity",
                captured=tuple(str(value) for value in row.drawing_tokens),
                approved=str(row.mark),
                provenance=str(row.identity_provenance),
                source=source,
                contradictions=contradictions,
            ))
    return tuple(decisions)


def _member_sheet(
    schedule_row,
    *,
    source: SourceReference | None,
    section_matcher,
    output_dir: Path,
    revision: str,
    date: datetime.date,
) -> PilotArtifact:
    """Generate ONE member sheet through the existing single-part path, or raise."""
    if source is None:
        raise ValueError("no reviewed source reference was supplied for this member sheet.")
    if section_matcher is None:
        raise ValueError("no section matcher was supplied; the member's section cannot be resolved.")
    if not schedule_row.scheduled:
        raise ValueError("the schedule row does not carry the section, length and quantity needed.")
    section_name = schedule_row.approved_section or schedule_row.section
    row = {
        "mark": schedule_row.mark,
        "section_name": section_name,
        "length_mm": schedule_row.length_mm,
        "grade": schedule_row.grade,
        "quantity": schedule_row.quantity,
        "review_status": "extracted",
        "source_page": source.page,
        "source_drawing_id": source.drawing_id,
    }
    validated = real_member_to_validated_member(row, section_matcher)
    geometry = generate_geometry(validated)
    placement = MemberPlacement()
    placed = PlacedMember(
        mark=validated.mark,
        geometry=place_member_geometry(geometry, placement),
        placement=placement,
        validated_member=validated,
        quantity=schedule_row.quantity,
    )
    path = output_dir / f"{_safe_mark(schedule_row.mark)}-member.pdf"
    # The existing member drawing path uses ReportLab's normal (dated) canvas. Invariant mode
    # gives the pilot PDF a fixed metadata date so the manifest hashes are deterministic.
    previous = _rl_config.invariant
    _rl_config.invariant = 1
    try:
        generate_placed_member_fabrication_drawing_pdf(
            placed, path,
            material=validated.material,
            revision=revision,
            date=date,
            pilot_marking=PILOT_REVIEW_MARKING,
        )
    finally:
        _rl_config.invariant = previous
    return PilotArtifact(path=path, sha256=_sha256(path), artifact_kind="SINGLE_PART",
                         mark=schedule_row.mark)


def _assert_source_authority(
    *,
    source_authority: str,
    design_generation: Any,
    schedule: AssemblySchedule,
    assembly_reference: str,
    sources: Sequence[SourceReference],
    diagnostic_replay: bool,
) -> None:
    """Refuse any authority the package cannot actually stand behind.

    `RECORDED_SOURCE_REPLAY` is the diagnostic authority the pilot has always had: it
    composes from the project's recorded sources, which may include ASSEMBLY and
    FABRICATION shop drawings. It must never be presented as a design-source derivation,
    and it is refused unless the caller passes `diagnostic_replay=True` explicitly.

    `DESIGN_SOURCE_GENERATION` is available only with the gate's own result, and the
    schedule must be that result's schedule (object identity, not an equal-looking copy).
    Every cited source must be one of the gate's admitted design documents. A caller cannot
    obtain this authority by asserting it, by supplying a replayed schedule, or by adding a
    shop-drawing citation to a gated schedule.
    """
    if source_authority not in GENERATION_AUTHORITIES:
        raise ValueError(
            f"source_authority {source_authority!r} is not one of "
            f"{list(GENERATION_AUTHORITIES)}.")
    if source_authority != GENERATION_AUTHORITY_DESIGN_SOURCE:
        if design_generation is not None:
            raise ValueError(
                "a design generation result was supplied under recorded-source replay "
                "authority; the package is never half-design and half-replay.")
        # M3 — the replay path is a DIAGNOSTIC pathway, not a generation authority. It is
        # available only when the caller explicitly asks for it, so a default call cannot
        # quietly emit an A006-labelled artifact composed from every recorded document.
        if not diagnostic_replay:
            raise ValueError(
                "recorded-source replay is a DIAGNOSTIC pathway and is not authorised for "
                "generation. Pass diagnostic_replay=True explicitly to build a diagnostic "
                "package, or supply a DesignSourceGeneration with "
                "DESIGN_SOURCE_GENERATION authority to build a design-source package.")
        return

    # Imported here rather than at module import: the pilot is an output builder, and the
    # gate module is not otherwise a dependency of it.
    from app.cad_engine.a006_design_generation import DesignSourceGeneration

    if not isinstance(design_generation, DesignSourceGeneration):
        raise ValueError(
            "DESIGN_SOURCE_GENERATION authority requires the gate's own "
            "DesignSourceGeneration; an authority string alone proves nothing.")
    if design_generation.assembly_reference != assembly_reference:
        raise ValueError(
            f"the design generation is for assembly "
            f"{design_generation.assembly_reference!r}, not {assembly_reference!r}.")
    if design_generation.schedule is not schedule:
        raise ValueError(
            "the schedule is not the gated design-source schedule; a package never claims "
            "design-source authority for rows it did not receive from the gate.")
    admitted_drawings = {
        citation.drawing_number
        for source in design_generation.admitted_sources
        for citation in source.pages
        if citation.drawing_number
    }
    admitted_drawings |= {
        source.drawing_number
        for source in design_generation.admitted_sources
        if source.drawing_number
    }
    unknown = sorted({
        source.drawing_id for source in sources
        if source.drawing_id not in admitted_drawings
    })
    if unknown:
        raise ValueError(
            f"the package cites {unknown}, which are not pages of any admitted design "
            "source; a design-source package never cites comparison material.")


def _authority_projection(
    source_authority: str, design_generation: Any,
) -> dict[str, Any]:
    """The manifest's statement of what this package's rows are derived from.

    Both branches state `independent_verification` and `fabrication_readiness` explicitly, so
    a reader cannot mistake a PILOT status for either. The replay branch says in words that
    no design-source gate was applied.
    """
    if source_authority == GENERATION_AUTHORITY_DESIGN_SOURCE:
        return {
            "authority": GENERATION_AUTHORITY_DESIGN_SOURCE,
            "diagnostic_replay": False,
            "design_source_gate": design_generation.as_mapping(),
            "independent_verification": design_generation.independent_verification,
            "fabrication_readiness": design_generation.fabrication_readiness,
            "note": (
                "Rows are derived from registered, identity-verified DESIGN sources only. "
                "This is still a PILOT review artifact: captured completeness is not "
                "independent verification, and no fabrication readiness is claimed."
            ),
        }
    return {
        "authority": GENERATION_AUTHORITY_RECORDED_SOURCE_REPLAY,
        "diagnostic_replay": True,
        "authorised_for_generation": False,
        "production_package": False,
        "design_source_gate": {
            "status": "NOT_APPLIED",
            "statement": (
                "This package composes from the project's recorded sources WITHOUT a "
                "design-source role gate. Assembly, fabrication, GA and amendment documents "
                "may therefore have contributed. It is diagnostic/comparison evidence and "
                "is NOT a design-source derivation. It is not authorised for generation."
            ),
        },
        "independent_verification": "NOT_VERIFIED",
        "fabrication_readiness": "NOT_READY",
    }


def build_a006_pilot_package(
    schedule: AssemblySchedule,
    output_dir: str | Path,
    *,
    assembly_reference: str = "A006",
    project_id: str | None = None,
    project_id_label: str | None = None,
    source_references: Sequence[SourceReference] = (),
    source_weights_kg: Mapping[str, float] | None = None,
    weight_source: str | None = None,
    weld_note: str | None = None,
    weld_sources: Sequence[str] = (),
    catalogue_missing: Sequence[tuple[str, str]] = (),
    section_matcher: Any = None,
    member_sources: Mapping[str, SourceReference] | None = None,
    row_source_labels: Mapping[str, str] | None = None,
    connection_blocker: str | None = None,
    limitations: Sequence[str] = (),
    date: datetime.date = PILOT_DATE,
    source_authority: str = GENERATION_AUTHORITY_RECORDED_SOURCE_REPLAY,
    design_generation: Any = None,
    diagnostic_replay: bool = False,
) -> PilotReviewPackage:
    """Build the A006 pilot package, or raise on a missing required input.

    Required source inputs: at least one `SourceReference`, the verbatim `weld_note` and at
    least one attributed weld source. Missing required evidence is a REFUSAL, never a guessed
    value. The package's status is `PILOT` when the schedule state is `COMPLETE`, otherwise
    `INCOMPLETE`; it is never `READY`.

    `project_id` is optional, but it is NEVER presented unqualified: a known
    `OFFLINE_FIXTURE_PROJECT_IDS` value is labelled here, and any other ID requires an
    explicit `project_id_label`. A raw ID with no label is a REFUSAL, not a rendered value.
    """
    if not isinstance(schedule, AssemblySchedule):
        raise TypeError("schedule must be an AssemblySchedule.")
    if not isinstance(assembly_reference, str) or not assembly_reference.strip():
        raise ValueError("assembly_reference must be a non-empty string.")
    # THE SCHEDULE'S OWN ASSEMBLY IS NOT A LABEL THE CALLER MAY CHANGE. A package that
    # titled one assembly's rows as another's would attribute every row to the wrong
    # assembly, and no page citation could repair it afterwards.
    if schedule.assembly_reference != assembly_reference:
        raise ValueError(
            f"the schedule is for assembly {schedule.assembly_reference!r}, not "
            f"{assembly_reference!r}; a package is never relabelled to another assembly."
        )
    # A project ID is NEVER presented on its own. The offline fixture IDs are labelled here,
    # so no caller can omit the qualification; any other ID must carry its verified label.
    if project_id is not None:
        if not isinstance(project_id, str) or not project_id.strip():
            raise ValueError("project_id must be a non-empty string or None.")
        if project_id_label is None and project_id in OFFLINE_FIXTURE_PROJECT_IDS:
            project_id_label = f"{project_id} ({OFFLINE_FIXTURE_PROJECT_LABEL})"
        if not isinstance(project_id_label, str) or not project_id_label.strip():
            raise ValueError(
                "project_id was supplied without a project_id_label; a project ID is never "
                "presented unlabelled. Supply the verified label, or omit project_id.")
    if not source_references:
        raise ValueError("at least one source reference is required for the pilot package.")
    if not isinstance(weld_note, str) or not weld_note.strip():
        raise ValueError("the source weld note is required; the pilot never invents one.")
    if not weld_sources:
        raise ValueError("the weld note must be attributed to at least one source.")
    _assert_source_authority(
        source_authority=source_authority,
        design_generation=design_generation,
        schedule=schedule,
        assembly_reference=assembly_reference,
        sources=tuple(source_references),
        diagnostic_replay=diagnostic_replay,
    )
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    sources = tuple(source_references)
    # Each decision cites the row's OWN statements. The package's source list is still
    # printed in full, but it is never stamped onto a decision as if every source supported it.
    decisions = _decisions(schedule)
    missing_catalogue = tuple(catalogue_missing)
    member_sources = dict(member_sources or {})
    weights = dict(source_weights_kg or {})

    status = PILOT_STATUS if schedule.state == "COMPLETE" else PILOT_STATUS_INCOMPLETE
    member_artifacts: list[PilotArtifact] = []
    blocked: list[PilotBlockedItem] = []
    #: A spelling collision is a verdict about IDENTITY, not a tidy-up job: two captured
    #: spellings that this schedule cannot tell apart must not each release a sheet.
    collision_marks = {
        mark for group in getattr(schedule, "spelling_variants", ()) for mark in group
    }

    # ---- member sheets where the offline matcher can actually resolve the section ------
    for row in schedule.rows:
        # A sheet is released only for a row the schedule can STAND BEHIND: placed by a
        # source statement or an approved decision, free of unsettled value conflicts, and
        # not one spelling of a collision. The production package applies the same rule;
        # a pilot that skipped it would hand the fabricator a sheet for a member whose
        # membership or values are still disputed.
        refusal = None
        if row.mark in collision_marks:
            refusal = (
                "the mark has a spelling collision in the captured statements; no approved "
                "identity decision resolves it, so this sheet would pick one spelling."
            )
        elif not row.placed:
            refusal = (
                "no source statement and no approved decision places this mark in the "
                "assembly."
            )
        elif row.unresolved_conflicts:
            refusal = "unresolved conflict: " + "; ".join(row.unresolved_conflicts)
        if refusal is not None:
            blocked.append(PilotBlockedItem(
                code="MEMBER_SHEET_BLOCKED",
                detail=f"{row.mark}: member sheet not generated — {refusal}",
                mark=row.mark,
            ))
            continue
        try:
            member_artifacts.append(_member_sheet(
                row,
                source=member_sources.get(row.mark),
                section_matcher=section_matcher,
                output_dir=output_dir,
                revision="2",
                date=date,
            ))
        except (GeometryValidationError, DrawingValidationError, ValueError, TypeError) as error:
            blocked.append(PilotBlockedItem(
                code="MEMBER_SHEET_BLOCKED",
                detail=(
                    f"{row.mark}: member sheet not generated — {type(error).__name__}: {error}"
                ),
                mark=row.mark,
            ))

    # ---- explicit capability blockers --------------------------------------------------
    blocked.insert(0, PilotBlockedItem(
        code="CONNECTION_DRAWINGS_UNSUPPORTED",
        detail=(
            connection_blocker or
            "A006's source connections are welded sub-connections; the current CAD/drawing path "
            "supports only a reviewed END_PLATE connection with a plate and holes. No A006 "
            "connection drawing was generated; the FABS source sheets are cited as evidence only."
        ),
    ))
    for section, consequence in missing_catalogue:
        blocked.append(PilotBlockedItem(
            code="CATALOGUE_SECTION_MISSING",
            detail=f"{section}: {consequence}",
        ))
    if schedule.state != "COMPLETE":
        blocked.append(PilotBlockedItem(
            code="SCHEDULE_NOT_COMPLETE",
            detail=(
                f"the existing decision contract reports schedule state {schedule.state!r}; "
                "the pilot records it as unresolved and does not release it as COMPLETE."
            ),
        ))
    for row in schedule.rows:
        if not (isinstance(row.grade, str) and row.grade.strip()
                and row.grade.strip().upper() != "NOT SPECIFIED"):
            blocked.append(PilotBlockedItem(
                code="GRADE_NOT_STATED",
                detail=f"{row.mark}: the schedule carries no source-stated grade.",
                mark=row.mark,
            ))
        if not row.scheduled:
            blocked.append(PilotBlockedItem(
                code="SCHEDULE_ROW_INCOMPLETE",
                detail=f"{row.mark}: section, length or quantity is not complete for a schedule row.",
                mark=row.mark,
            ))
    unresolved_weight_marks = [
        row.mark for row in schedule.rows if row.unit_weight_kg_per_m is None
    ]
    if weights and unresolved_weight_marks:
        blocked.append(PilotBlockedItem(
            code="WEIGHTS_SOURCE_STATED_CATALOGUE_UNRESOLVED",
            detail=(
                f"schedule weights are source-stated ({weight_source or 'source reference'}); "
                f"catalogue unit weights are unresolved for marks {unresolved_weight_marks}, "
                "so no catalogue-derived weight is claimed."
            ),
        ))
    blocked.append(PilotBlockedItem(
        code="ENGINEERING_VERIFICATION_NOT_PERFORMED",
        detail=(
            "this pilot is not verified for engineering or dimensional correctness; 7AG "
            "identity/integrity checks and 7AQ/7AR acceptance/packaging are not applied."
        ),
    ))
    blocked.append(PilotBlockedItem(
        code="FABRICATION_READY_NOT_CLAIMED",
        detail="pilot review artifact only — never READY and never fabrication-ready.",
    ))
    blocked.sort(key=lambda item: (item.code, item.mark or "", item.detail))

    # ---- the standalone schedule sheet --------------------------------------------------
    # The SHEET carries concise, explicit category lines; the MANIFEST below carries every
    # blocked item's full detail. This keeps the sheet readable without hiding a blocker.
    member_blocks = sorted({
        item.mark for item in blocked
        if item.code == "MEMBER_SHEET_BLOCKED" and item.mark
    })
    sheet_blocked: list[str] = []
    if any(item.code == "CONNECTION_DRAWINGS_UNSUPPORTED" for item in blocked):
        sheet_blocked.append(
            "CONNECTION DRAWINGS: none generated — A006's welded sub-connections are outside the "
            "current END_PLATE path; see manifest."
        )
    if member_blocks:
        sheet_blocked.append(
            "MEMBER SHEETS BLOCKED: " + ", ".join(member_blocks)
            + " — see manifest for the exact catalogue refusals."
        )
    if missing_catalogue:
        sheet_blocked.append(
            "CATALOGUE SECTIONS MISSING: "
            + ", ".join(section for section, _ in missing_catalogue)
            + " — member sheets/weights blocked; see missing-catalogue block."
        )
    if weights:
        sheet_blocked.append(
            "WEIGHTS: source-stated only; catalogue weights are unresolved for the missing sections."
        )
    sheet_blocked.extend([
        "VERIFICATION: identity/integrity only; no engineering or dimensional verification.",
        "STATUS: PILOT — never READY or fabrication-ready.",
    ])

    # A caller may still supply display labels, but when it does not the row's SOURCE column is
    # derived from the row's own cited statements. A hand-written map can name a page that never
    # stated the row; the statements cannot, because they are the citations the schedule built.
    row_sources_for_sheet = (
        dict(row_source_labels) if row_source_labels is not None
        else {row.mark: _row_source(row) for row in schedule.rows}
    )

    schedule_pdf = output_dir / f"{_safe_mark(assembly_reference)}-schedule.pdf"
    schedule_pdf.write_bytes(build_assembly_schedule_pdf(
        schedule,
        assembly_reference=assembly_reference,
        project_id=project_id,
        project_id_label=project_id_label,
        status=status,
        source_references=[source.as_text() for source in sources],
        row_sources=row_sources_for_sheet,
        decisions=[
            f"{decision.field}: {list(decision.captured)} -> {decision.approved} "
            f"({decision.provenance}; {decision.source})"
            + (f" — CONTRADICTED BY {list(decision.contradictions)}"
               if decision.contradictions else "")
            for decision in decisions
        ],
        source_weights_kg=weights,
        weight_source=weight_source,
        weld_note=weld_note,
        weld_sources=weld_sources,
        missing_catalogue=missing_catalogue,
        blocked_items=sheet_blocked,
        limitations=limitations,
    ))
    artifacts = [
        PilotArtifact(path=schedule_pdf, sha256=_sha256(schedule_pdf),
                      artifact_kind="ASSEMBLY_SCHEDULE"),
        *member_artifacts,
    ]

    # ---- manifest ----------------------------------------------------------------------
    row_projection: list[dict[str, Any]] = []
    for row in schedule.rows:
        row_projection.append({
            "mark": row.mark,
            "section": row.section,
            "approved_section": row.approved_section,
            "length_mm": row.length_mm,
            "quantity": row.quantity,
            "grade": row.grade,
            "unit_weight_kg_per_m": row.unit_weight_kg_per_m,
            "total_weight_kg": row.total_weight_kg,
            "source_weight_kg": weights.get(row.mark),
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
            # Pages naming this mark under a different assembly: cited, never counted as
            # statements about this one.
            "contradicting_statements": list(row.contradicting_statements),
        })

    artifacts_projection = [
        {
            "filename": artifact.path.name,
            "artifact_kind": artifact.artifact_kind,
            "mark": artifact.mark,
            "sha256": artifact.sha256,
        }
        for artifact in artifacts
    ]
    manifest_items = (
        ("schema", PILOT_SCHEMA),
        ("status", status),
        ("status_meaning", PILOT_SCOPE_STATEMENT),
        # WHAT THE ROWS ARE DERIVED FROM. A design-source package names its gate result; the
        # default replay path says plainly that no gate was applied. Neither is a readiness
        # claim, and both state verification/readiness as NOT_VERIFIED / NOT_READY.
        ("generation_authority", _authority_projection(
            source_authority, design_generation)),
        # STAGE 51K4 — EXPLICIT SEGREGATION OF THE DIAGNOSTIC PILOT.
        # This package is composed from a REPLAYED `AssemblySchedule` and cited source
        # labels. It reads no source-document bytes and makes no source-byte identity
        # claim. It is not the production shop-drawing package and must never be mistaken
        # for one; the production package refuses unless every contributing document's
        # bytes hash to its recorded identity.
        ("source_identity", {
            "status": "NOT_VERIFIED",
            "basis": "DIAGNOSTIC_PILOT_REPLAYED_SCHEDULE",
            "source_byte_identity": "NOT_ESTABLISHED",
            "source_authenticity": "SOURCE_AUTHENTICITY_NOT_VERIFIED",
            "production_package": False,
            "note": (
                "Offline pilot/diagnostic artifact only. No source-document bytes were read "
                "or hashed for this package; every source reference is a recorded label. "
                "This is NOT a source-verified fabrication package."
            ),
        }),
        ("assembly", {
            "project_id": project_id,
            "project_id_label": project_id_label,
            "assembly_reference": assembly_reference,
            "schedule_state": schedule.state,
        }),
        ("weight_basis", {
            "kind": "SOURCE_LINE_TOTAL",
            "note": (
                "Source LINE WEIGHT values are the source material list's line totals for the "
                "stated quantity; they are not catalogue unit weights."
            ),
        }),
        ("source_references", [
            {"drawing_id": source.drawing_id, "page": source.page,
             "revision": source.revision, "role": source.role}
            for source in sources
        ]),
        ("decisions", [
            {"field": decision.field, "captured": list(decision.captured),
             "approved": decision.approved, "provenance": decision.provenance,
             "source": decision.source,
             "contradictions": list(decision.contradictions)}
            for decision in decisions
        ]),
        ("schedule_rows", row_projection),
        # A collision is a schedule verdict that survives into the package. Without this key
        # the only trace was a generic incomplete schedule, which does not say WHICH marks
        # could not be told apart.
        ("spelling_variants", [list(group) for group in schedule.spelling_variants]),
        ("artifacts", artifacts_projection),
        ("missing_catalogue_sections", [
            {"section": section, "consequence": consequence}
            for section, consequence in missing_catalogue
        ]),
        ("blocked_items", [
            {"code": item.code, "detail": item.detail, "mark": item.mark}
            for item in blocked
        ]),
        ("limitations", list(limitations)),
    )
    manifest = dict(manifest_items)
    manifest_path = output_dir / "pilot-manifest.json"
    manifest_path.write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8",
    )

    if status not in PILOT_STATUSES:  # defensive; READY is not in the vocabulary
        raise ValueError(f"invalid pilot status {status!r}.")
    return PilotReviewPackage(
        status=status,
        schedule_state=schedule.state,
        project_id=project_id,
        project_id_label=project_id_label,
        assembly_reference=assembly_reference,
        artifacts=tuple(artifacts),
        source_references=sources,
        decisions=decisions,
        schedule_rows=tuple(schedule.rows),
        blocked_items=tuple(blocked),
        missing_catalogue_sections=missing_catalogue,
        limitations=tuple(limitations),
        manifest=manifest_items,
        manifest_path=manifest_path,
        output_dir=output_dir,
        source_authority=source_authority,
        design_generation=design_generation,
    )
