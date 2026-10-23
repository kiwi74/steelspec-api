"""
Report-only field rules for AI extraction output.

WHAT THIS MODULE IS. A set of checks over the `members` / `connections` arrays a vision
reading returns, each of which states a way a reading can be WRONG IN A KNOWN WAY —
observed, not hypothesised: every rule below exists because a real reading of the
Cheltenham steel-detail sheets made exactly that mistake.

WHAT IT IS NOT, and this is the whole point:

  - REPORT ONLY. Every function returns `ValidationIssue`s in the shape
    `app/validation/rules.py` already defines. Nothing here rewrites a value, fills a
    gap, drops an entry, or rejects a page. A reading that fails every rule here is still
    a reading, and the page is still `parse_failed=False` with its members and its
    connections intact — the caller decides what to do with a finding.
  - NOT A SOURCE OF ENGINEERING TRUTH. A rule can say "this value is not on the page it
    claims to come from" when the page's own text says so. It cannot say what the value
    SHOULD be, and no rule ever proposes one.
  - NOT THE MEMBER VALIDATION PATH. `app/validation/rules.py` already validates member
    rows against the section catalogue (`validate_extraction`, `consolidate_members`,
    `fold_mark_format_anomalies`). Those semantics are untouched; this module only READS
    `MARK_ANOMALY_HINT` from there, so the two agree on what a section token looks like
    instead of each keeping its own idea.

THE RULES THAT NEED THE PAGE. Four rules can only be decided against the page the reading
came from — its caption set and its callout text. When that evidence is not supplied,
those rules DO NOT FIRE. Firing without it would be guessing about a page nobody checked,
which is the exact failure these rules exist to catch."""

import re

from app.validation.rules import MARK_ANOMALY_HINT, ValidationIssue

__all__ = [
    "SECTION_TOKEN_HINT", "WELD_CALLOUT_HINT", "PLATE_CALLOUT_HINT",
    "check_section_used_as_mark", "check_bolt_groups", "check_plate_dimensions",
    "check_plate_types", "check_material_field", "check_weld_sizes",
    "check_detail_references", "check_missing_components", "check_region_extraction",
]

#: A section designation wherever it appears: the existing mark-anomaly hint (which
#: already understands "P1 89x5 SHS" and "150PFC"), plus a whitespace-tolerant form for
#: the "<number> <KEYWORD>" spelling the detail sheets also use ("150 PFC", "100 x 6 SHS"
#: is covered by the hint). Reusing the hint rather than writing a second detector is
#: deliberate: two patterns that disagree about what a section is would be worse than one.
SECTION_TOKEN_HINT = re.compile(
    MARK_ANOMALY_HINT.pattern
    + r"|\b\d{2,3}\s+(?:PFC|UB|UC|SHS|RHS|CHS|EA|UA|FL|TFC|PFC)\b",
    re.IGNORECASE,
)

#: A weld callout as the drawings write it: "FWAR" (fillet weld all round), "6FWAR",
#: "5FW", "SFWAR", "6FW TO SHS". The leading number, when present, is the weld SIZE.
WELD_CALLOUT_HINT = re.compile(r"(?<![\w.])(\d{1,2})?\s*FW(?:AR)?(?![\w])", re.IGNORECASE)

#: A bolt designation this system can report. Anything else is unrecognised, not wrong.
BOLT_SIZE_HINT = re.compile(r"^M\d{1,2}$", re.IGNORECASE)

#: A plate callout as these sheets write it — the word, which is all that is needed to ask
#: whether the PAGE states a plate at all. The sheets write both "150 x 75 x 6 PLATE." and
#: the abbreviation "150 x 75 x 6 PL.".
PLATE_CALLOUT_HINT = re.compile(r"\bPLATE\b|\bPL\b", re.IGNORECASE)

#: Fillet welds outside this range are implausible on these drawings; a value outside it
#: is reported, never corrected.
_MIN_WELD_MM, _MAX_WELD_MM = 3, 20


def _norm(text) -> str:
    """Lowercase, underscores to spaces, runs of whitespace collapsed — so "end_plate",
    "End Plate" and "end  plate" are one string when comparing a reported label against
    the page's own words."""
    return re.sub(r"\s+", " ", str(text or "").replace("_", " ")).strip().lower()


def _ref_norm(text) -> str:
    """A detail reference in one spelling: "1/SD14", "1-SD14", "1 SD14" -> "1-sd14"."""
    return re.sub(r"[\s/]+", "-", str(text or "").strip().lower())


def _issue(rule, message, *, entity_type="connection", page=None, severity="MEDIUM",
           status="WARNING") -> ValidationIssue:
    return ValidationIssue(
        status=status, severity=severity, rule=rule, entity_type=entity_type,
        message=message, sources=[] if page is None else [{"page": page}],
    )


def check_section_used_as_mark(members, connections, *, page=None):
    """A member MARK that is really a SECTION DESIGNATION.

    The mistake the sheets invite: a callout reads "150 x 100 x 5 RHS" with no mark on it,
    and a reading puts the whole section string where the mark belongs. `rules.py` already
    repairs this shape for member rows (`fold_mark_format_anomalies`) and this rule does
    NOT repair it — it reports it, because a corrected mark is a reading the system made
    rather than one the drawing stated.

    It deliberately does NOT infer a mark from a section: the finding says the field holds
    the wrong KIND of string, and nothing here invents the mark that should have been
    there. These sheets carry no marks at all, so for them the honest reading is no mark."""
    issues = []
    for entry in members or ():
        if not isinstance(entry, dict):
            continue
        mark = entry.get("mark")
        if isinstance(mark, str) and SECTION_TOKEN_HINT.search(mark):
            issues.append(_issue(
                "SECTION_USED_AS_MARK",
                f"member mark {mark!r} is a section designation, not a mark; the drawing "
                "labels this element by section, and a mark is never inferred from one.",
                entity_type="steel_member", page=entry.get("source_page") or page,
            ))
    for entry in connections or ():
        if not isinstance(entry, dict):
            continue
        for value in entry.get("connects_members") or ():
            if isinstance(value, str) and SECTION_TOKEN_HINT.search(value):
                issues.append(_issue(
                    "SECTION_USED_AS_MEMBER_MARK",
                    f"connection {entry.get('detail_reference')!r} lists "
                    f"{value!r} among the members it joins, which is a section "
                    "designation; a section is never a member mark.",
                    page=page,
                ))
    return issues


def check_bolt_groups(connections, *, page=None):
    """Bolt groups that are not a countable, recognisable group.

    Two distinct findings, kept apart because they mean different things: a bolt whose
    SIZE is unreadable is a reading problem, while a bolt with no QUANTITY is a group
    nobody can order — a fabrication drawing that says "M16" and not how many is not
    usable, and silently treating a missing count as one bolt is how a wrong drawing
    gets made."""
    issues = []
    for entry in connections or ():
        if not isinstance(entry, dict):
            continue
        for bolt in entry.get("bolts") or ():
            if not isinstance(bolt, dict):
                issues.append(_issue(
                    "BOLT_ENTRY_NOT_AN_OBJECT",
                    f"connection {entry.get('detail_reference')!r} reports a bolt entry "
                    f"that is not an object ({bolt!r}).", page=page,
                ))
                continue
            size = bolt.get("size")
            if size is not None and not BOLT_SIZE_HINT.match(str(size).strip()):
                issues.append(_issue(
                    "BOLT_SIZE_UNRECOGNISED",
                    f"connection {entry.get('detail_reference')!r} reports bolt size "
                    f"{size!r}, which is not a bolt designation (expected e.g. 'M16').",
                    page=page,
                ))
            quantity = bolt.get("quantity")
            if quantity is None:
                issues.append(_issue(
                    "BOLT_GROUP_UNQUANTIFIED",
                    f"connection {entry.get('detail_reference')!r} reports bolt size "
                    f"{size!r} with no quantity; the group cannot be counted, and a "
                    "missing count is never read as one bolt.", severity="HIGH",
                    status="REVIEW_REQUIRED", page=page,
                ))
            elif isinstance(quantity, bool) or not isinstance(quantity, int) or quantity < 1:
                issues.append(_issue(
                    "BOLT_QUANTITY_INVALID",
                    f"connection {entry.get('detail_reference')!r} reports bolt quantity "
                    f"{quantity!r}, which is not a positive whole number.", severity="HIGH",
                    status="REVIEW_REQUIRED", page=page,
                ))
    return issues


def check_plate_dimensions(connections, *, page=None):
    """A plate that does not state all three of thickness, width and depth.

    All three or none: a plate described by two of its three dimensions cannot be made,
    and the missing one is exactly the dimension a reader would otherwise supply from
    memory. A plate with NO dimensions is reported too — an unquantified plate is not a
    plate the drawing specified."""
    issues = []
    for entry in connections or ():
        if not isinstance(entry, dict):
            continue
        for plate in entry.get("plates") or ():
            if not isinstance(plate, dict):
                issues.append(_issue(
                    "PLATE_ENTRY_NOT_AN_OBJECT",
                    f"connection {entry.get('detail_reference')!r} reports a plate entry "
                    f"that is not an object ({plate!r}).", page=page,
                ))
                continue
            missing = [name for name in ("thickness_mm", "width_mm", "depth_mm")
                       if plate.get(name) is None]
            if missing:
                issues.append(_issue(
                    "PLATE_DIMENSIONS_INCOMPLETE",
                    f"connection {entry.get('detail_reference')!r} reports a "
                    f"{plate.get('type')!r} plate with no {', '.join(missing)}; a plate "
                    "states all three dimensions or it is not specified.", page=page,
                ))
            for name in ("thickness_mm", "width_mm", "depth_mm"):
                value = plate.get(name)
                if value is None:
                    continue
                if isinstance(value, bool) or not isinstance(value, (int, float)) or value <= 0:
                    issues.append(_issue(
                        "PLATE_DIMENSION_INVALID",
                        f"connection {entry.get('detail_reference')!r} reports plate "
                        f"{name}={value!r}, which is not a positive number.", page=page,
                    ))
    return issues


def check_plate_types(connections, *, page_text=None, page=None):
    """A plate TYPE the page does not state.

    The detail sheets name a plate by its DIMENSIONS ("200 x 120 x 6 PLATE") and never by
    a classification; "base plate", "end plate" and "cleat" are the system's vocabulary,
    not the drawing's. So a type label is unsupported unless the page's own text carries
    it. This is the rule that catches 1/SD14's correct `200 x 120 x 6` being reported as a
    "base plate": the numbers are right there on the sheet, the classification is not.

    Without `page_text` the rule cannot tell an attested label from an invented one, so it
    does not fire — see the module docstring."""
    if page_text is None:
        return []
    page_words = _norm(page_text)
    issues = []
    for entry in connections or ():
        if not isinstance(entry, dict):
            continue
        for plate in entry.get("plates") or ():
            if not isinstance(plate, dict):
                continue
            label = plate.get("type")
            if label is None:
                continue
            if _norm(label) and _norm(label) not in page_words:
                issues.append(_issue(
                    "PLATE_TYPE_NOT_ON_PAGE",
                    f"connection {entry.get('detail_reference')!r} classifies a plate as "
                    f"{label!r}, which this page does not state; a plate's classification "
                    "is never inferred, and the drawing names plates by their dimensions.",
                    page=page,
                ))
    return issues


def check_material_field(connections, *, page_text=None, page=None):
    """A `material` that is a WELD CALLOUT or a SECTION, not a material.

    Observed on 4/SD11: a reading put the callout "6FWAR" in the material field. A weld
    callout and a section designation are both things this system has other fields for,
    and neither is a grade — a grade is a designation the page states, and when the page
    states none the honest value is null.

    `page_text` is accepted for a uniform call signature and is NOT used: this finding
    does not depend on the page. A weld callout in a material field is the wrong KIND of
    string wherever it was read from, so the rule fires with or without the page."""
    issues = []
    for entry in connections or ():
        if not isinstance(entry, dict):
            continue
        material = entry.get("material")
        if not isinstance(material, str) or not material.strip():
            continue
        if WELD_CALLOUT_HINT.search(material):
            issues.append(_issue(
                "MATERIAL_IS_A_WELD_CALLOUT",
                f"connection {entry.get('detail_reference')!r} reports material "
                f"{material!r}, which is a weld callout — a weld size is not a material "
                "grade, and the page states no grade here.", severity="HIGH",
                status="REVIEW_REQUIRED", page=page,
            ))
        elif SECTION_TOKEN_HINT.search(material):
            issues.append(_issue(
                "MATERIAL_IS_A_SECTION",
                f"connection {entry.get('detail_reference')!r} reports material "
                f"{material!r}, which is a section designation, not a material grade.",
                severity="HIGH", status="REVIEW_REQUIRED", page=page,
            ))
    return issues


def check_weld_sizes(connections, *, page_text=None, page=None):
    """A weld size that is not a weld callout on this page.

    Observed on 4/SD11: the callout reads "6FWAR" and "15" is a nearby DISTANCE
    dimension; the reading reported a 15 mm weld. The rule compares the reported size
    against the sizes the page's own callouts state — evidence, not a plausibility guess —
    and separately reports a size outside the plausible fillet range, which catches the
    same mistake when the page text is unavailable."""
    stated = set()
    if page_text is not None:
        stated = {int(size) for size in WELD_CALLOUT_HINT.findall(page_text) if size}
    issues = []
    for entry in connections or ():
        if not isinstance(entry, dict):
            continue
        for weld in entry.get("welds") or ():
            if not isinstance(weld, dict):
                continue
            size = weld.get("size_mm")
            if size is None:
                continue
            if isinstance(size, bool) or not isinstance(size, (int, float)):
                issues.append(_issue(
                    "WELD_SIZE_INVALID",
                    f"connection {entry.get('detail_reference')!r} reports weld size "
                    f"{size!r}, which is not a number.", page=page,
                ))
                continue
            if not (_MIN_WELD_MM <= float(size) <= _MAX_WELD_MM):
                issues.append(_issue(
                    "WELD_SIZE_IMPLAUSIBLE",
                    f"connection {entry.get('detail_reference')!r} reports a "
                    f"{size} mm weld; a fillet weld on these details is "
                    f"{_MIN_WELD_MM}-{_MAX_WELD_MM} mm, and a value outside that range is "
                    "usually a dimension read as a weld size.", page=page,
                ))
            elif stated and int(size) not in stated:
                issues.append(_issue(
                    "WELD_SIZE_NOT_ON_PAGE",
                    f"connection {entry.get('detail_reference')!r} reports a {size} mm "
                    f"weld, but this page's callouts state only {sorted(stated)} mm; the "
                    "size is not the one the drawing gives.", page=page,
                ))
    return issues


def check_detail_references(connections, *, page_captions=None, page=None):
    """A `detail_reference` that is not one of the page's own captions.

    `page_captions` is the set of caption identifiers read off the page (the "<n>-SD<n>"
    strings in its text layer). The observed failure was a reading reporting `1-SD19` and
    `2-SD18` for a sheet whose captions are SD10/SD11/SD14/SD15 — references to details
    that do not exist. Without the caption set the rule cannot run and does not fire."""
    if page_captions is None:
        return []
    known = {_ref_norm(c) for c in page_captions}
    issues = []
    for entry in connections or ():
        if not isinstance(entry, dict):
            continue
        reference = entry.get("detail_reference")
        if reference is None:
            continue
        if _ref_norm(reference) not in known:
            issues.append(_issue(
                "DETAIL_REFERENCE_NOT_ON_PAGE",
                f"connection names detail reference {reference!r}, which is not one of "
                f"this page's captions ({sorted(page_captions)}); a reading is never "
                "referred to a detail the page does not carry.", severity="HIGH",
                status="REVIEW_REQUIRED", page=page,
            ))
    return issues


def check_missing_components(connections, *, page_text=None, page=None):
    """A component the PAGE states that the reading does not record.

    Asked at the finest granularity the evidence supports, and no finer:

      * **PER CONNECTION — a BOLTED connection that records no plate.** Bolts pass through
        something; on a page that states a plate, a bolted joint with no plate has lost
        one. This is what catches the 2/SD12 reading, where the third connection reported
        its `2/M12` bolts and no plate, while the sheet states `100 x 75 x 8 6FWAR`
        bolted and welded to a T-cut. A connection that records no bolts is NOT reported:
        a welded-only joint legitimately has no plate, and flagging it would make the rule
        fire on the correct 1/SD14 reading's all-welded connection.
      * **PER READING — a page that states a SIZED weld callout while no connection
        records any weld at all.** This is what catches the 4/SD11 reading, where `6FWAR`
        was recorded in `material` and the weld list came back empty.

    THE SCHEMA GAP THIS WORKS AROUND, stated rather than papered over: a connection
    carries no address for the callout it came from, so "the page states a plate
    SOMEWHERE" is the strongest thing that can be established about a component nobody
    recorded — which is why the weld question is asked per READING rather than per
    connection. A page-count comparison ("the sheet states three plates, the reading
    reports two") was deliberately NOT implemented: the sheets write the same callout more
    than once AND write some components without the word PLATE at all (`100 x 75 x 8
    6FWAR`), so a count would be a guess dressed as arithmetic.

    NO ASSOCIATION IS ASSERTED. The findings name the page, the connection and the
    component KIND — never a member, and never which callout is the missing one. Nothing
    is moved, added or removed: a reading missing a component stays a reading missing a
    component, and the human decides what to do about it."""
    if page_text is None:
        return []
    entries = [c for c in (connections or ()) if isinstance(c, dict)]
    if not entries:
        return []
    issues: list[ValidationIssue] = []

    if PLATE_CALLOUT_HINT.search(page_text):
        for entry in entries:
            if entry.get("bolts") and not entry.get("plates"):
                issues.append(_issue(
                    "MISSING_PLATE_COMPONENT",
                    f"connection {entry.get('detail_reference')!r} reports "
                    f"{len(entry['bolts'])} bolt group(s) and no plate, while this page "
                    "states a plate; bolts pass through a plate, and a bolted joint that "
                    "records no plate is missing one. WHICH plate, and which member it "
                    "belongs to, is not stated and is never inferred here.",
                    severity="HIGH", status="REVIEW_REQUIRED", page=page,
                ))

    stated = sorted({int(size) for size in WELD_CALLOUT_HINT.findall(page_text) if size})
    if stated and not any(entry.get("welds") for entry in entries):
        issues.append(_issue(
            "MISSING_WELD_COMPONENT",
            f"this page states weld callout(s) of {stated} mm and no connection in this "
            "reading records a weld; the weld was either dropped or recorded in a field "
            "that is not the weld list (a weld callout found in `material` is reported "
            "separately). Nothing is moved between fields here.",
            severity="HIGH", status="REVIEW_REQUIRED", page=page,
        ))
    return issues


def check_region_extraction(members, connections, *, page_text=None, page_captions=None,
                            page=None):
    """Every field rule over one reading's `members` and `connections`, in a stable order.

    Returns findings only — nothing is corrected, dropped or rejected. `page_text` and
    `page_captions` are the evidence the page-dependent rules need; when they are omitted
    those rules are skipped rather than guessed at."""
    issues = []
    issues += check_section_used_as_mark(members, connections, page=page)
    issues += check_bolt_groups(connections, page=page)
    issues += check_plate_dimensions(connections, page=page)
    issues += check_plate_types(connections, page_text=page_text, page=page)
    issues += check_material_field(connections, page_text=page_text, page=page)
    issues += check_weld_sizes(connections, page_text=page_text, page=page)
    issues += check_detail_references(connections, page_captions=page_captions, page=page)
    issues += check_missing_components(connections, page_text=page_text, page=page)
    return issues
