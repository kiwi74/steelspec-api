"""SELBY C1136 SHEET 005 — PACKAGE-LEVEL COMPLETENESS (not engineering approval).

WHAT THIS ANSWERS
=================
    "does this package CONTAIN every required, source-traceable view?"

It is deliberately separate from three neighbouring questions:

  * TEXT PARITY (`selby_sheet_005_parity`) asks whether the printed values match the
    source's own text layer.
  * 7AR PACKAGE READINESS asks whether the accepted connection artifacts were written
    correctly and coherently.
  * 7AS FABRICATOR ACCEPTANCE asks whether the reviewer can find each drawing's
    information.

None of those is a statement that the required view SET is complete. In particular, 7AS
evaluates the package's drawing ITEMS and knows nothing about the supplemental
OVERALL ELEVATION / SECTION C-C views, and a package can be written READY with no
supplemental views at all when its caller declares no `required_views`. This module makes
the required set explicit and checks it independently:

  * OVERALL ELEVATION and SECTION C-C — supplemental views with stable drawing numbers,
    parent assembly `SHEET-005`, the pinned source SHA-256 and a source citation;
  * VIEW A-A and VIEW B-B — the two primary connection drawings, each carrying the source
    drawing identity and pinned hash;
  * the six single-part sheets (005, CL004, PL008, PL018, PL025, PL032), each linked to one
    of those two connection drawings;
  * the six-row source material list with the source weights and the source totals;
  * the source general notes and every compound plate label;
  * the explicit UNVERIFIED classification of the PL018 SECTION C-C representation.

INDEPENDENT REQUIREMENTS, NOT SELF-AGREEMENT
============================================
The expected inventory comes from the reviewed source evidence: the source member rows,
`SOURCE_CONNECTION_MEMBERS`, the source hole/pattern values, and the package item's recorded
human plate/hole decisions. The gate additionally requires:

  * every packaged item to be GENERATED and VERIFIED, and every view VERIFIED;
  * each connection's member block to match the reviewed member sequence;
  * each reviewed hole-bearing plate (the connection's hole-pattern owner) to carry its
    reviewed `PLATE:`/`HOLES:`/`PATTERN:` component-detail evidence;
  * each part's observed/text section, length and quantity to match the source member row;
  * the source revision to be the reviewed revision;
  * exactly the required connection, part and supplemental-view counts (no extras).

A package is never complete merely because its generated artifacts agree with one another.

COMPLETENESS IS NOT APPROVAL
============================
A COMPLETE verdict says only that the required, traceable views are present. It never says
the engineering is right, that a fabricator may build from the package, or that PL018's
section representation has been resolved. `engineering_approved` and `fabrication_ready`
are always False, and the unresolved items are named in `unverified_items`.
"""
from __future__ import annotations

import dataclasses
from io import BytesIO
from typing import Any

from app.accuracy.selby_sheet_005 import (
    GENERAL_NOTES,
    SOURCE_CL004_HOLE_EVIDENCE,
    SOURCE_CONNECTION_HOLES,
    SOURCE_CONNECTION_MEMBERS,
    SOURCE_CONNECTION_PATTERNS,
    SOURCE_CONNECTION_PLATE_LABELS,
    SOURCE_DOCUMENT_SHA256,
    SOURCE_DRAWING_ID,
    SOURCE_MEMBERS,
    SOURCE_REVISION,
    SOURCE_ROWS,
)
from app.cad_engine.drawing_dispatch import OUTPUT_STATUS_GENERATED
from app.cad_engine.drawing_output_verification import VERIFICATION_STATUS_VERIFIED
from app.cad_engine.exception_resolution import (
    TASK_PROVIDE_HOLE_DIAMETER,
    TASK_PROVIDE_PLATE,
)
from app.cad_engine.multi_member_connection import MEMBER_LABEL_LETTERS
from app.accuracy.selby_sheet_005_inventory import SELBY_SHEET_005_SOURCE_ISSUE_NOTE
from app.drawing_generator.selby_005_assembly_views import (
    OVERALL_DRAWING_NUMBER,
    PARENT_ASSEMBLY,
    SECTION_CC_DRAWING_NUMBER,
)

__all__ = [
    "COMPLETE",
    "INCOMPLETE",
    "SATISFIED",
    "MISSING",
    "FAILED",
    "CompletenessCheck",
    "PackageCompleteness",
    "evaluate_package_completeness",
    "REQUIRED_SUPPLEMENTAL_VIEWS",
    "REQUIRED_CONNECTIONS",
    "REQUIRED_PART_MARKS",
    "UNVERIFIED_ITEMS",
]

COMPLETE = "COMPLETE"
INCOMPLETE = "INCOMPLETE"

SATISFIED = "SATISFIED"
MISSING = "MISSING"
FAILED = "FAILED"

#: Supplemental view → the ONE stable drawing number each must carry.
REQUIRED_SUPPLEMENTAL_VIEWS = {
    "OVERALL ELEVATION": OVERALL_DRAWING_NUMBER,
    "SECTION C-C": SECTION_CC_DRAWING_NUMBER,
}

#: Connection view → the marker its primary package item's identity must contain.
REQUIRED_CONNECTIONS = {
    "VIEW A-A": "VIEW-AA",
    "VIEW B-B": "VIEW-BB",
}

REQUIRED_PART_MARKS = tuple(SOURCE_MEMBERS)

_PL018_MARKER = "PL018 SECTION REPRESENTATION: UNVERIFIED"

#: Every known unresolved engineering requirement for the Selby sheet-005 package.
#: These are REPORTING limitations: they must remain visible in the acceptance/package/7AS
#: layers, but they do not by themselves decide artifact verification or package readiness.
UNVERIFIED_ITEMS = (
    "PL018 SECTION C-C representation: the source draws the plate EDGE-ON with "
    "undimensioned bolt heads; the 2 X 18 layout (96|140|62 along 298; 31|129 across 160) "
    "is dimensioned only in VIEW B-B. The generated face view keeps its single circle and "
    "states the boundary; resolving the section representation remains an engineering "
    "decision.",
    "CL004 hole detail: the source page-5 CL004 detail draws 2 x Ø18 holes in the cleat "
    "itself on a 165 x 90 leg face, with a 38|90|37 chain along the 165 mm length and a "
    "45|45 chain across the 90 leg (hole line on the leg centreline). The mapping of that "
    "face onto the angle's two legs, the datum/end orientation of the asymmetric 38|37 "
    "chain, and the CL004-to-PL008 attachment offset/orientation are not established "
    "(the attachment is explicitly NOT DIMENSIONED IN SOURCE). The A-A connection drawing "
    "carries the source 2 x 18 and 38|90|37 evidence and marks the attachment UNVERIFIED; "
    "no separate hole-bearing CL004 part detail is generated.",
    SELBY_SHEET_005_SOURCE_ISSUE_NOTE,
)

#: Backward-compatible private alias used inside this module.
_UNVERIFIED_ITEMS = UNVERIFIED_ITEMS


@dataclasses.dataclass(frozen=True)
class CompletenessCheck:
    """One required element of the package, and whether it is present and traceable."""

    requirement: str
    status: str
    detail: str

    @property
    def satisfied(self) -> bool:
        return self.status == SATISFIED

    def as_dict(self) -> dict[str, str]:
        return {"requirement": self.requirement, "status": self.status,
                "detail": self.detail}


@dataclasses.dataclass(frozen=True)
class PackageCompleteness:
    """The frozen completeness verdict. NOT an engineering or fabrication approval."""

    verdict: str
    checks: tuple[CompletenessCheck, ...]
    engineering_approved: bool
    fabrication_ready: bool
    unverified_items: tuple[str, ...]

    @property
    def complete(self) -> bool:
        return self.verdict == COMPLETE

    @property
    def unsatisfied(self) -> tuple[CompletenessCheck, ...]:
        return tuple(check for check in self.checks if check.status != SATISFIED)

    def by_requirement(self, requirement: str) -> CompletenessCheck | None:
        return next((check for check in self.checks
                     if check.requirement == requirement), None)

    def as_dict(self) -> dict[str, Any]:
        return {
            "verdict": self.verdict,
            "engineering_approved": self.engineering_approved,
            "fabrication_ready": self.fabrication_ready,
            "unverified_items": list(self.unverified_items),
            "checks": [check.as_dict() for check in self.checks],
        }


def _slug(name: str) -> str:
    return name.lower().replace(" ", "-")


def _norm(value: str) -> str:
    return " ".join(value.split()).casefold()


def _observed(item) -> dict:
    """The artifact's own title-block observation, as a plain mapping."""
    return dict(getattr(item, "observed", ()) or ())


def _human_answer(item, task_type: str):
    """One applied human decision's answer for a task type, or None.

    Read from the package item's preserved audit; this is the REVIEWED requirement, not
    a generated value. A decision explicitly marked not applied contributes nothing.
    """
    audit = dict(getattr(item, "audit", ()) or ())
    for decision in audit.get("human_decisions", ()) or ():
        if not isinstance(decision, dict) or decision.get("task_type") != task_type:
            continue
        if decision.get("applied") is False:
            continue
        return decision.get("answer")
    return None


def _expected_pattern_text(view_name: str) -> str | None:
    """The component-detail PATTERN line the source's own H/V values imply."""
    pattern = SOURCE_CONNECTION_PATTERNS.get(view_name) or {}
    horizontal = pattern.get("H")
    vertical = pattern.get("V")
    if horizontal is not None and vertical is not None:
        return f"PATTERN: {horizontal:g} H × {vertical:g} V"
    if vertical is not None:
        return f"PATTERN: {vertical:g} V"
    if horizontal is not None:
        return f"PATTERN: {horizontal:g} H"
    return None


def _pdf_text(artifact) -> str | None:
    """The artifact's own PDF text, from its evaluated bytes. None when unreadable."""
    from pypdf import PdfReader

    data = getattr(artifact, "source_bytes", None)
    if not isinstance(data, (bytes, bytearray)) or not data:
        return None
    try:
        return "\n".join(page.extract_text() or ""
                         for page in PdfReader(BytesIO(data)).pages)
    except Exception:  # noqa: BLE001 — an unreadable artifact is a failed requirement
        return None


def evaluate_package_completeness(package) -> PackageCompleteness:
    """Check the required Selby sheet-005 view set against one fabricated package.

    Read-only: it never regenerates, repairs or writes anything. It accepts the genuine
    package record (7AR's `FabricationDrawingPackage`) and reports each requirement as
    SATISFIED, MISSING (absent) or FAILED (present but not traceable).
    """
    items = tuple(getattr(package, "items", ()) or ())
    views = tuple(getattr(package, "views", ()) or ())
    package_status = getattr(package, "status", None)

    checks: list[CompletenessCheck] = []

    def add(requirement: str, status: str, detail: str) -> None:
        checks.append(CompletenessCheck(requirement=requirement, status=status,
                                        detail=detail))

    text_cache: dict[int, str | None] = {}

    def text_of(artifact) -> str | None:
        key = id(artifact)
        if key not in text_cache:
            text_cache[key] = _pdf_text(artifact)
        return text_cache[key]

    # ---- the package itself must be the READY artifact set ---------------------------
    add("package.status",
        SATISFIED if package_status == "READY" else FAILED,
        "the package is READY." if package_status == "READY" else
        f"the package is {package_status!r}; a blocked or refused package is not complete.")

    # ---- identities are stable and unique across items AND views ---------------------
    identities = [(getattr(item, "drawing_number", None), getattr(item, "filename", None))
                  for item in items]
    identities += [(getattr(view, "drawing_number", None), getattr(view, "filename", None))
                   for view in views]
    missing_identity = [pair for pair in identities if not pair[0] or not pair[1]]
    numbers = [number for number, _ in identities]
    filenames = [filename for _, filename in identities]
    duplicate_numbers = sorted({number for number in numbers if numbers.count(number) > 1})
    duplicate_files = sorted({name for name in filenames if filenames.count(name) > 1})
    identity_problems = []
    if missing_identity:
        identity_problems.append(f"{len(missing_identity)} artifact(s) carry no drawing "
                                 "number or filename")
    if duplicate_numbers:
        identity_problems.append(f"duplicate drawing number(s): {duplicate_numbers}")
    if duplicate_files:
        identity_problems.append(f"duplicate filename(s): {duplicate_files}")
    add("identity.unique",
        SATISFIED if not identity_problems else FAILED,
        "every item and view carries a unique drawing number and filename."
        if not identity_problems else "; ".join(identity_problems) + ".")

    # ---- supplemental views: exact required count, then identity/provenance ----------
    add("views.count",
        SATISFIED if len(views) == len(REQUIRED_SUPPLEMENTAL_VIEWS) else FAILED,
        f"exactly {len(REQUIRED_SUPPLEMENTAL_VIEWS)} supplemental views are packaged."
        if len(views) == len(REQUIRED_SUPPLEMENTAL_VIEWS) else
        f"{len(views)} supplemental view(s) are packaged; the source requires "
        f"{len(REQUIRED_SUPPLEMENTAL_VIEWS)}.")
    for source_view, expected_number in REQUIRED_SUPPLEMENTAL_VIEWS.items():
        requirement = f"view.{_slug(source_view)}"
        matches = [view for view in views
                   if getattr(view, "source_view", None) == source_view]
        if not matches:
            add(requirement, MISSING,
                f"required source view {source_view!r} is not packaged.")
            continue
        if len(matches) > 1:
            add(requirement, FAILED,
                f"{len(matches)} views claim source view {source_view!r}; the identity is "
                "not stable.")
            continue
        view = matches[0]
        problems = []
        if getattr(view, "drawing_number", None) != expected_number:
            problems.append(f"drawing number is {getattr(view, 'drawing_number', None)!r}, "
                            f"not {expected_number!r}")
        if getattr(view, "parent_assembly", None) != PARENT_ASSEMBLY:
            problems.append(f"parent assembly is "
                            f"{getattr(view, 'parent_assembly', None)!r}, not "
                            f"{PARENT_ASSEMBLY!r}")
        if getattr(view, "source_document_sha256", None) != SOURCE_DOCUMENT_SHA256:
            problems.append("the pinned source SHA-256 is not recorded")
        if not getattr(view, "source_citation", None):
            problems.append("no source citation is recorded")
        if getattr(view, "status", None) != "VERIFIED":
            problems.append(f"view status is {getattr(view, 'status', None)!r}, not "
                            "'VERIFIED'")
        text = text_of(view)
        if text is None:
            problems.append("the view's PDF text is unreadable")
        else:
            for needle in (expected_number, PARENT_ASSEMBLY, source_view,
                           SOURCE_DOCUMENT_SHA256):
                if needle not in text:
                    problems.append(f"the view does not print {needle!r}")
        add(requirement, SATISFIED if not problems else FAILED,
            f"{expected_number} is present, VERIFIED, parent {PARENT_ASSEMBLY}, and "
            "prints its source hash and view." if not problems else "; ".join(problems))

    # ---- connection drawings: identity, source provenance, parent assembly ----------
    primaries = [item for item in items
                 if getattr(item, "artifact_kind", None) is None]
    add("connections.count",
        SATISFIED if len(primaries) == len(REQUIRED_CONNECTIONS) else FAILED,
        f"exactly {len(REQUIRED_CONNECTIONS)} primary connection drawings are packaged."
        if len(primaries) == len(REQUIRED_CONNECTIONS) else
        f"{len(primaries)} primary connection drawing(s) are packaged; the source requires "
        f"{len(REQUIRED_CONNECTIONS)}.")
    required_connection_ids: set[str] = set()
    connection_texts: dict[str, str] = {}
    #: Reviewed hole-pattern owner mark -> (plate answer, hole answer, source view).
    #: These come from the package item's preserved human decisions, never from the
    #: generated PDF's own contents.
    reviewed_hole_plates: dict[str, tuple[dict, dict, str]] = {}
    for view_name, marker in REQUIRED_CONNECTIONS.items():
        requirement = f"connection.{_slug(view_name)}"
        matches = [
            item for item in primaries
            if marker in f"{getattr(item, 'connection_id', '') or ''} "
                         f"{getattr(item, 'source_filename', '') or ''}".upper()
        ]
        if not matches:
            add(requirement, MISSING,
                f"the {view_name} connection drawing is not packaged.")
            continue
        if len(matches) > 1:
            add(requirement, FAILED,
                f"{len(matches)} primary items claim {view_name}; the identity is not "
                "stable.")
            continue
        item = matches[0]
        connection_id = getattr(item, "connection_id", None) or ""
        if connection_id:
            required_connection_ids.add(connection_id)
        problems = []
        for field in ("drawing_number", "connection_id", "source_filename"):
            if not getattr(item, field, None):
                problems.append(f"no {field}")
        text = text_of(item)
        if text is None:
            problems.append("the drawing's PDF text is unreadable")
        else:
            connection_texts[view_name] = text
            for needle in (SOURCE_DRAWING_ID, SOURCE_DOCUMENT_SHA256, "005"):
                if needle not in text:
                    problems.append(f"the drawing does not print {needle!r}")
        expected_members = SOURCE_CONNECTION_MEMBERS.get(view_name, ())
        observed = _observed(item)
        observed_marks = tuple(
            observed.get(f"member_{letter.lower()}_mark")
            for letter in MEMBER_LABEL_LETTERS
            if observed.get(f"member_{letter.lower()}_mark"))
        if observed_marks != expected_members:
            problems.append(
                f"the reviewed members {expected_members} are not the drawing's observed "
                f"member block {observed_marks}")
        if text is not None:
            normalized_text = _norm(text)
            for index, expected_mark in enumerate(expected_members):
                label = MEMBER_LABEL_LETTERS[index]
                block = f"MEMBER {label} {expected_mark}"
                if _norm(block) not in normalized_text:
                    problems.append(
                        f"the drawing does not print the reviewed member block {block!r}")
        plate_answer = _human_answer(item, TASK_PROVIDE_PLATE)
        hole_answer = _human_answer(item, TASK_PROVIDE_HOLE_DIAMETER)
        owner_mark = None
        if isinstance(plate_answer, dict):
            owner_mark = (plate_answer.get("hole_pattern_owner_mark")
                          or plate_answer.get("plate_mark"))
        if isinstance(owner_mark, str) and owner_mark.strip():
            reviewed_hole_plates[owner_mark.strip().upper()] = (
                plate_answer, hole_answer, view_name)
        else:
            problems.append("the reviewed plate identity is not recorded")
        if not isinstance(hole_answer, dict):
            problems.append("the reviewed hole pattern identity is not recorded")
        else:
            source_holes = SOURCE_CONNECTION_HOLES.get(view_name)
            if source_holes is not None:
                source_quantity, source_diameter = source_holes
                if (hole_answer.get("quantity"), hole_answer.get("diameter_mm")) != (
                        source_quantity, source_diameter):
                    problems.append(
                        "the reviewed hole pattern "
                        f"{hole_answer.get('quantity')!r} × "
                        f"Ø{hole_answer.get('diameter_mm')!r} disagrees with the source's "
                        f"{source_quantity!r} × Ø{source_diameter!r}")
        add(requirement, SATISFIED if not problems else FAILED,
            f"{connection_id or view_name} is present with its source identity, pinned "
            f"SHA-256, reviewed members {expected_members} and parent assembly 005."
            if not problems else "; ".join(problems))

    # ---- CL004's OWN source hole evidence (connection drawing; no part detail) --------
    a_a_text = connection_texts.get("VIEW A-A")
    if a_a_text is None:
        add("connection.a-a.cl004-holes", MISSING,
            "the VIEW A-A connection drawing is not packaged, so CL004's source hole "
            "evidence cannot be represented.")
    else:
        normalized_a_a = _norm(a_a_text)
        cl004 = SOURCE_CL004_HOLE_EVIDENCE
        expected_along = "|".join(
            f"{value:g}" for value in cl004["chain_along_length_mm"])
        expected_holes = (
            f"{cl004['hole_count']} x {cl004['hole_diameter_mm']:g}")
        missing = [
            needle for needle in
            (cl004["mark"], expected_holes, expected_along, "UNVERIFIED")
            if _norm(needle) not in normalized_a_a
        ]
        add("connection.a-a.cl004-holes",
            SATISFIED if not missing else FAILED,
            "the VIEW A-A connection drawing carries CL004's source 2 x 18 and 38|90|37 "
            "evidence and marks the attachment offset/orientation UNVERIFIED; no separate "
            "hole-bearing CL004 part detail is established."
            if not missing else
            "the VIEW A-A connection drawing does not carry CL004's source hole evidence: "
            f"{missing}.")

    # ---- the six single-part sheets --------------------------------------------------
    parts = [item for item in items
             if getattr(item, "artifact_kind", None) == "SINGLE_PART"]
    by_mark = {(getattr(item, "piece_mark", None) or "").upper(): item for item in parts}
    expected_marks = {mark.upper() for mark in REQUIRED_PART_MARKS}
    missing_marks = sorted(expected_marks - set(by_mark))
    extra_marks = sorted(set(by_mark) - expected_marks)
    add("parts.count",
        SATISFIED if len(parts) == len(REQUIRED_PART_MARKS)
        and not missing_marks and not extra_marks else FAILED,
        f"all {len(REQUIRED_PART_MARKS)} single-part sheets are packaged."
        if len(parts) == len(REQUIRED_PART_MARKS)
        and not missing_marks and not extra_marks else
        f"{len(parts)} part sheet(s); missing {missing_marks}; unexpected {extra_marks}.")
    for mark in REQUIRED_PART_MARKS:
        requirement = f"parts.{mark}"
        item = by_mark.get(mark.upper())
        if item is None:
            add(requirement, MISSING, f"the {mark} single-part sheet is not packaged.")
            continue
        problems = []
        if required_connection_ids and getattr(item, "connection_id", None) \
                not in required_connection_ids:
            problems.append(f"its parent connection {getattr(item, 'connection_id', None)!r} "
                            "is not one of the required connection drawings")
        text = text_of(item)
        if text is None:
            problems.append("the part sheet's PDF text is unreadable")
        else:
            if mark.casefold() not in _norm(text):
                problems.append(f"the part sheet does not print its mark {mark!r}")
            if SOURCE_DRAWING_ID.casefold() not in _norm(text):
                problems.append(f"the part sheet does not print {SOURCE_DRAWING_ID!r}")
        observed = _observed(item)
        expected_member = SOURCE_MEMBERS[mark]
        if str(observed.get("mark") or "") != mark:
            problems.append(
                f"the part sheet's observed mark is {observed.get('mark')!r}, not {mark!r}")
        if _norm(str(observed.get("member_a_section") or "")) \
                != _norm(expected_member["section"]):
            problems.append(
                f"its observed section is {observed.get('member_a_section')!r}, not "
                f"{expected_member['section']!r}")
        expected_length = f"{expected_member['length_mm']} mm"
        if _norm(str(observed.get("member_a_length") or "")) != _norm(expected_length):
            problems.append(
                f"its observed length is {observed.get('member_a_length')!r}, not "
                f"{expected_length!r}")
        if str(observed.get("quantity") or "") != str(expected_member["quantity"]):
            problems.append(
                f"its observed quantity is {observed.get('quantity')!r}, not "
                f"{expected_member['quantity']!r}")
        if text is not None:
            normalized_text = _norm(text)
            for expected_text in (
                    f"SECTION {expected_member['section']}",
                    f"LENGTH {expected_member['length_mm']} mm",
                    f"QTY {expected_member['quantity']}"):
                if _norm(expected_text) not in normalized_text:
                    problems.append(
                        f"the part sheet does not print {expected_text!r}")
        add(requirement, SATISFIED if not problems else FAILED,
            f"the {mark} part sheet is present, linked to its connection, and names the "
            "source drawing." if not problems else "; ".join(problems))

    # ---- reviewed hole-bearing plates: component-detail evidence ---------------------
    for owner_mark, (plate_answer, hole_answer, view_name) in sorted(
            reviewed_hole_plates.items()):
        requirement = f"part.plate-detail.{owner_mark}"
        item = by_mark.get(owner_mark)
        if item is None:
            add(requirement, MISSING,
                f"the reviewed hole-bearing plate {owner_mark} has no part sheet.")
            continue
        if not isinstance(hole_answer, dict):
            add(requirement, FAILED,
                "the reviewed hole pattern identity is not recorded; the plate's required "
                "hole evidence cannot be established.")
            continue
        problems: list[str] = []
        text = text_of(item)
        if text is None:
            problems.append("the part sheet's PDF text is unreadable")
        else:
            normalized = " ".join(text.split())
            width = plate_answer.get("width_mm")
            depth = plate_answer.get("depth_mm")
            thickness = plate_answer.get("thickness_mm")
            if all(
                    isinstance(value, (int, float)) and not isinstance(value, bool)
                    for value in (width, depth, thickness)):
                expected_plate = (
                    f"PLATE: {width:g} × {depth:g} × {thickness:g} mm")
                if expected_plate not in normalized:
                    problems.append(f"its detail does not print {expected_plate!r}")
            else:
                problems.append("the reviewed plate dimensions are incomplete")
            quantity = hole_answer.get("quantity")
            diameter = hole_answer.get("diameter_mm")
            if isinstance(quantity, int) and not isinstance(quantity, bool) \
                    and isinstance(diameter, (int, float)) \
                    and not isinstance(diameter, bool):
                expected_holes = f"HOLES: {quantity} × Ø{diameter:g}"
                if expected_holes not in normalized:
                    problems.append(
                        "its detail does not print the reviewed hole pattern "
                        f"{expected_holes!r}; a generic detail omits it")
            else:
                problems.append("the reviewed hole count/diameter is incomplete")
            expected_pattern = _expected_pattern_text(view_name)
            if expected_pattern is None:
                problems.append(
                    "the source's hole-pattern dimensions are not recorded")
            elif expected_pattern not in normalized:
                problems.append(f"its detail does not print {expected_pattern!r}")
        add(requirement, SATISFIED if not problems else FAILED,
            f"{owner_mark} is a reviewed hole-bearing plate from {view_name}; its detail "
            "prints the reviewed plate, hole and pattern evidence."
            if not problems else "; ".join(problems))

    # ---- the six-row source material list, source weights and totals -----------------
    connection_text = " ".join(
        text for item in primaries if (text := text_of(item)) is not None)
    normalised_connection_text = _norm(connection_text)
    missing_rows = [
        row[0] for row in SOURCE_ROWS
        if _norm(row[7]) not in normalised_connection_text
    ]
    add("material-list.source-rows",
        SATISFIED if not missing_rows else MISSING,
        "all six source rows print with their source weight and area."
        if not missing_rows else
        f"source material-list row(s) missing from the connection drawings: {missing_rows}.")
    totals = [total for total in ("6.73", "222.0")
              if total not in normalised_connection_text]
    add("material-list.source-totals",
        SATISFIED if not totals else MISSING,
        "the source totals 6.73 m2 / 222.0 kg are printed."
        if not totals else f"missing source total(s): {totals}.")

    # ---- source general notes and compound plate labels ------------------------------
    missing_notes = [note for note in GENERAL_NOTES
                     if _norm(note) not in normalised_connection_text]
    add("notes.general",
        SATISFIED if not missing_notes else MISSING,
        "all source general notes are printed." if not missing_notes else
        f"missing source note(s): {missing_notes}.")
    missing_labels = [
        label for labels in SOURCE_CONNECTION_PLATE_LABELS.values()
        for label in labels
        if _norm(label) not in normalised_connection_text
    ]
    add("labels.compound-plates",
        SATISFIED if not missing_labels else MISSING,
        "every source compound plate label is printed." if not missing_labels else
        f"missing compound plate label(s): {missing_labels}.")

    # ---- the unresolved PL018 classification must remain explicit --------------------
    section_view = next(
        (view for view in views if getattr(view, "source_view", None) == "SECTION C-C"),
        None)
    section_text = text_of(section_view) if section_view is not None else None
    add("classification.pl018-section",
        SATISFIED if section_text is not None and _PL018_MARKER in section_text else FAILED,
        "SECTION C-C states that the PL018 representation is UNVERIFIED and that the hole "
        "layout is VIEW B-B evidence." if section_text is not None
        and _PL018_MARKER in section_text else
        "SECTION C-C does not carry the PL018 UNVERIFIED classification.")

    # ---- recorded verification of every packaged artifact ---------------------------
    verification_problems: list[str] = []
    for item in items:
        if getattr(item, "verification_status", None) != VERIFICATION_STATUS_VERIFIED:
            verification_problems.append(
                f"{getattr(item, 'drawing_number', '?')} verification is "
                f"{getattr(item, 'verification_status', None)!r}")
        if getattr(item, "dispatch_output_status", None) != OUTPUT_STATUS_GENERATED:
            verification_problems.append(
                f"{getattr(item, 'drawing_number', '?')} dispatch is "
                f"{getattr(item, 'dispatch_output_status', None)!r}")
    for view in views:
        if getattr(view, "status", None) != VERIFICATION_STATUS_VERIFIED:
            verification_problems.append(
                f"view {getattr(view, 'drawing_number', '?')} status is "
                f"{getattr(view, 'status', None)!r}")
    add("verification.required-artifacts",
        SATISFIED if not verification_problems else FAILED,
        "every packaged item is GENERATED and VERIFIED, and every view is VERIFIED."
        if not verification_problems else "; ".join(verification_problems))

    # ---- the reviewed source revision ------------------------------------------------
    revision_problems: list[str] = []
    for item in items:
        observed_revision = _observed(item).get("revision")
        text = text_of(item)
        text_has_revision = (
            text is not None
            and _norm(f"REV {SOURCE_REVISION}") in _norm(text))
        if observed_revision != SOURCE_REVISION or not text_has_revision:
            revision_problems.append(
                f"{getattr(item, 'drawing_number', '?')} records revision "
                f"{observed_revision!r} in its observation and "
                f"{'prints' if text_has_revision else 'does not print'} "
                f"REV {SOURCE_REVISION!r}")
    add("revision.source",
        SATISFIED if not revision_problems else FAILED,
        f"every packaged sheet records source revision {SOURCE_REVISION!r}."
        if not revision_problems else "; ".join(revision_problems))

    verdict = (COMPLETE if package_status == "READY"
               and all(check.status == SATISFIED for check in checks)
               else INCOMPLETE)
    return PackageCompleteness(
        verdict=verdict,
        checks=tuple(checks),
        # Completeness never implies engineering or fabrication approval.
        engineering_approved=False,
        fabrication_ready=False,
        unverified_items=_UNVERIFIED_ITEMS,
    )
