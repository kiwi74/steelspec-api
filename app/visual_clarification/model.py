"""M1.56H10 — the preliminary fabrication model and its update rules.

The model is small on purpose: it holds only the components this milestone
actually has real evidence for, and every fact carries the authority that
produced it. It is NOT a takeoff, a fabrication package or an approval.

The rules that matter:

  * a fact a fabricator confirms is `FABRICATOR_INTERPRETATION`, never
    `ENGINEER_CONFIRMATION` and never `FORMAL_ENGINEER_APPROVAL`;
  * a designer's or engineer's clarification is a clarification, not an
    approval;
  * no operation in this milestone assigns `APPROVED_FOR_RELEASE`;
  * updating a fact invalidates the checks that depend on it and recomputes
    them, so the next screen can show what changed;
  * a superseded source revision preserves the old decision and reverts the
    fact to its pre-decision value, flagged `SUPERSEDED`.
"""
from __future__ import annotations

import dataclasses
from collections.abc import Iterable, Mapping, Sequence
from typing import Any

from app.visual_clarification.domain import (
    APPROVAL_AUTHORITY,
    AUTHORITY_AI_AWAITING_REVIEW,
    AUTHORITY_CONFLICTED,
    AUTHORITY_DERIVED,
    AUTHORITY_DESIGNER_CLARIFICATION,
    AUTHORITY_ENGINEER_CONFIRMATION,
    AUTHORITY_FABRICATOR_INTERPRETATION,
    AUTHORITY_MISSING,
    AUTHORITY_SOURCE_SUPPORTED,
    AUTHORITY_SUPERSEDED,
    CHECK_BLOCKED,
    CHECK_NOT_APPLICABLE,
    CHECK_PENDING,
    CHECK_RESOLVED,
    ComponentCheck,
    ComponentState,
    ModelFact,
    PreliminaryModel,
    READINESS_APPROVED,
    READINESS_AWAITING_ENGINEER,
    READINESS_AWAITING_FABRICATOR,
    READINESS_AWAITING_FORMAL_APPROVAL,
    READINESS_BLOCKED,
    READINESS_CONFLICTED,
    READINESS_PRELIMINARY_REVIEW_ONLY,
    ResolvedItem,
    ResponseOption,
    STATUS_ACCEPTED,
    STATUS_CLOSED,
    STATUS_REJECTED,
    STATUS_SUPERSEDED,
    STATUS_ROUTED_TO_ENGINEER,
    STATUS_SENT,
    STATUS_VIEWED,
    STATUS_DRAFT,
    STATUS_READY_TO_SEND,
    STATUS_RESPONSE_RECEIVED,
    STATUS_REVIEW_REQUIRED,
    ROLE_ENGINEER,
    ROLE_DESIGNER,
    ROLE_FABRICATOR,
    Clarification,
)
from app.visual_clarification.domain import unique

__all__ = [
    "PROJECT_STATEMENT",
    "initial_model",
    "recompute",
    "apply_option_to_model",
    "supersede_decision_in_model",
    "component_snapshot",
    "open_clarification_roles",
]

PROJECT_STATEMENT = (
    "Preliminary, review-only model built from the real Sarsfield structural "
    "and architectural evidence. Nothing here is approved for fabrication, and "
    "no response can make it approved. Missing lengths, connections, quantities, "
    "grades and welds remain missing.")

_STRUCTURAL = "a006-design-structural-38958"
_ARCH_A3 = "a006-design-architectural-a3-160318"
_A1 = "a006-design-architectural-a1-160318"
_STRUCTURAL_SHA = "2c46c0da17574e788c0160e84085146f7312eaa4deb914fd2108a381a680deb7"
_A3_SHA = "ddc5619860165dbff77e6738f08813fe05b834a6eb498cb93ccb99a29e01d1e1"
_A1_SHA = "f932c9681af5247aab9ce710bbb7e5b5717c871662f808fb7ede4a19d14ef1e0"


def _fact(fact_id: str, value: Any, authority: str, source_id: str,
          source_sha: str, detail: str = "") -> ModelFact:
    return ModelFact(
        fact_id=fact_id, value=value, authority=authority, source_id=source_id,
        source_sha256=source_sha, detail=detail)


def _check(check_id: str, label: str, state: str, detail: str,
           depends_on: Sequence[str] = ()) -> ComponentCheck:
    return ComponentCheck(
        check_id=check_id, label=label, state=state, detail=detail,
        depends_on=tuple(depends_on))


def initial_model(project_id: str, now: str) -> PreliminaryModel:
    b6 = ComponentState(
        component_id="B6", mark="B6", label="250PFC beam",
        section="250PFC", section_authority=AUTHORITY_AI_AWAITING_REVIEW,
        facts=(
            _fact("section", "250PFC", AUTHORITY_AI_AWAITING_REVIEW,
                  _STRUCTURAL, _STRUCTURAL_SHA,
                  "Beam schedule on S101, S102 and S103 prints B6 = 250PFC; "
                  "an earlier raw 200PFC capture is preserved as pending review."),
            _fact("physical_arrangement", None, AUTHORITY_MISSING, _STRUCTURAL,
                  _STRUCTURAL_SHA,
                  "B6 plan labels are printed on S101 and S102. A mark is a type "
                  "designation; the two labels are not proof of one continuous "
                  "physical member."),
            _fact("member_length", None, AUTHORITY_MISSING, _STRUCTURAL,
                  _STRUCTURAL_SHA, "No length or cut is printed."),
            _fact("connection_design", None, AUTHORITY_MISSING, _STRUCTURAL,
                  _STRUCTURAL_SHA, "No S401 detail prints B6."),
            _fact("human_structural_review", None, AUTHORITY_MISSING, _STRUCTURAL,
                  _STRUCTURAL_SHA, "No genuine human structural review has been recorded."),
            _fact("formal_approval", None, AUTHORITY_MISSING, _STRUCTURAL,
                  _STRUCTURAL_SHA, "No formal engineering approval has been recorded."),
        ),
        checks=(
            _check("b6-source-identity", "Mark and section printed", CHECK_RESOLVED,
                   "B6 and 250PFC are printed; the reading still awaits human review.",
                   ("section",)),
            _check("b6-physical-arrangement", "Physical member arrangement", CHECK_PENDING,
                   "Are the S101 and S102 labels one continuous member or separate members?",
                   ("physical_arrangement",)),
            _check("b6-length-cut", "Member length and cut", CHECK_BLOCKED,
                   "Not printed; not inferred.", ("member_length",)),
            _check("b6-connection-design", "Connection design", CHECK_BLOCKED,
                   "No B6 connection detail located.", ("connection_design",)),
            _check("b6-human-structural-review", "Human structural review", CHECK_PENDING,
                   "All structural readings remain AI_AWAITING_REVIEW.",
                   ("human_structural_review",)),
            _check("b6-fabrication-release", "Fabrication release", CHECK_BLOCKED,
                   "Blocked until formal engineering approval, lengths, connections "
                   "and human review exist.",
                   ("formal_approval", "member_length", "connection_design",
                    "human_structural_review")),
        ),
        readiness=READINESS_AWAITING_FABRICATOR,
        blockers=("physical arrangement", "member length", "connection design",
                  "formal engineering approval"),
        conflicts=(),
    )
    b5 = ComponentState(
        component_id="B5", mark="B5", label="250UB31 beam",
        section="250UB31", section_authority=AUTHORITY_AI_AWAITING_REVIEW,
        facts=(
            _fact("section", "250UB31", AUTHORITY_AI_AWAITING_REVIEW,
                  _STRUCTURAL, _STRUCTURAL_SHA,
                  "Beam schedule prints B5 = 250UB31 on S101, S102 and S103."),
            _fact("plan_continuity", None, AUTHORITY_MISSING, _STRUCTURAL,
                  _STRUCTURAL_SHA,
                  "B5 has one printed plan label (S102, beside the stair void); "
                  "S101 and S103 print it only in the schedule."),
            _fact("member_length", None, AUTHORITY_MISSING, _STRUCTURAL,
                  _STRUCTURAL_SHA, "No length or cut is printed."),
            _fact("connection_design", None, AUTHORITY_MISSING, _STRUCTURAL,
                  _STRUCTURAL_SHA, "No S401 detail prints B5."),
            _fact("human_structural_review", None, AUTHORITY_MISSING, _STRUCTURAL,
                  _STRUCTURAL_SHA, "No genuine human structural review has been recorded."),
            _fact("formal_approval", None, AUTHORITY_MISSING, _STRUCTURAL,
                  _STRUCTURAL_SHA, "No formal engineering approval has been recorded."),
        ),
        checks=(
            _check("b5-source-identity", "Mark and section printed", CHECK_RESOLVED,
                   "B5 and 250UB31 are printed; the reading still awaits human review.",
                   ("section",)),
            _check("b5-plan-continuity", "Physical continuity at the stair void",
                   CHECK_PENDING,
                   "The plan label sits beside the stair void; the printed line's "
                   "continuity is a physical interpretation.",
                   ("plan_continuity",)),
            _check("b5-length-cut", "Member length and cut", CHECK_BLOCKED,
                   "Not printed; not inferred.", ("member_length",)),
            _check("b5-connection-design", "Connection design", CHECK_BLOCKED,
                   "No B5 connection detail located.", ("connection_design",)),
            _check("b5-human-structural-review", "Human structural review", CHECK_PENDING,
                   "All structural readings remain AI_AWAITING_REVIEW.",
                   ("human_structural_review",)),
            _check("b5-fabrication-release", "Fabrication release", CHECK_BLOCKED,
                   "Blocked until formal engineering approval, lengths, connections "
                   "and human review exist.",
                   ("formal_approval", "member_length", "connection_design",
                    "human_structural_review")),
        ),
        readiness=READINESS_AWAITING_FABRICATOR,
        blockers=("plan continuity", "member length", "connection design",
                  "formal engineering approval"),
        conflicts=(),
    )
    b14 = ComponentState(
        component_id="B14", mark="B14", label="150UB18 stair stringer",
        section="150UB18", section_authority=AUTHORITY_AI_AWAITING_REVIEW,
        facts=(
            _fact("section", "150UB18", AUTHORITY_AI_AWAITING_REVIEW,
                  _STRUCTURAL, _STRUCTURAL_SHA,
                  "S101 beam schedule prints B14 = 150UB18; plan label reads "
                  "B14(STRINGER) between numeric grids 5 and 6."),
            _fact("assembly_assignment", None, AUTHORITY_MISSING, _STRUCTURAL,
                  _STRUCTURAL_SHA,
                  "The location is consistent with the internal ST1 zone, but no "
                  "printed cross-reference assigns B14 to detail 70 or detail 73."),
            _fact("member_length", None, AUTHORITY_MISSING, _STRUCTURAL,
                  _STRUCTURAL_SHA, "No length, cut angle or end preparation is printed."),
            _fact("connection_design", None, AUTHORITY_MISSING, _STRUCTURAL,
                  _STRUCTURAL_SHA, "No B14 stringer connection is printed."),
            _fact("human_structural_review", None, AUTHORITY_MISSING, _STRUCTURAL,
                  _STRUCTURAL_SHA, "No genuine human structural review has been recorded."),
            _fact("formal_approval", None, AUTHORITY_MISSING, _STRUCTURAL,
                  _STRUCTURAL_SHA, "No formal engineering approval has been recorded."),
        ),
        checks=(
            _check("b14-source-identity", "Mark, section and grid location", CHECK_RESOLVED,
                   "B14(STRINGER), 150UB18 and grid 5-6 are printed; the reading "
                   "still awaits human review.", ("section",)),
            _check("b14-assembly-assignment", "Intended internal stair assembly",
                   CHECK_PENDING,
                   "Detail 70 or detail 73 is not printed as a cross-reference.",
                   ("assembly_assignment",)),
            _check("b14-length-cut", "Member length, cut and end preparation",
                   CHECK_BLOCKED, "Not printed; not inferred.", ("member_length",)),
            _check("b14-connection-design", "Stringer connection design", CHECK_BLOCKED,
                   "No B14 stringer connection is printed.", ("connection_design",)),
            _check("b14-human-structural-review", "Human structural review", CHECK_PENDING,
                   "All structural readings remain AI_AWAITING_REVIEW.",
                   ("human_structural_review",)),
            _check("b14-fabrication-release", "Fabrication release", CHECK_BLOCKED,
                   "Blocked until formal engineering approval, lengths, connections "
                   "and human review exist.",
                   ("formal_approval", "member_length", "connection_design",
                    "human_structural_review")),
        ),
        readiness=READINESS_AWAITING_FABRICATOR,
        blockers=("internal stair assignment", "length/cut", "connection design",
                  "formal engineering approval"),
        conflicts=(),
    )
    st2 = ComponentState(
        component_id="ST2", mark="ST2", label="exterior stair stringers",
        section="250PFC (architectural only)", section_authority=AUTHORITY_SOURCE_SUPPORTED,
        facts=(
            _fact("architectural_section", "250PFC each side", AUTHORITY_SOURCE_SUPPORTED,
                  _ARCH_A3, _A3_SHA,
                  "C-07.74 detail 74 (rev B) prints 250PFC stringers each side. "
                  "It prints no structural member mark."),
            _fact("architectural_location", "grid K / numeric grid 1-2",
                  AUTHORITY_SOURCE_SUPPORTED, _A1, _A1_SHA,
                  "AC-02.03 (rev C) labels the exterior stair ST2 at grid K."),
            _fact("structural_design_basis", None, AUTHORITY_MISSING, _STRUCTURAL,
                  _STRUCTURAL_SHA,
                  "No structural stringer mark, section or connection was located "
                  "on S100, S101, S102, S103 or S401."),
            _fact("structural_member_mark", None, AUTHORITY_MISSING, _STRUCTURAL,
                  _STRUCTURAL_SHA, "No structural member mark/section locates ST2."),
            _fact("connection_design", None, AUTHORITY_MISSING, _STRUCTURAL,
                  _STRUCTURAL_SHA, "No ST2 stringer connection or support design is printed."),
            _fact("member_length", None, AUTHORITY_MISSING, _STRUCTURAL,
                  _STRUCTURAL_SHA, "No structural member length is printed."),
            _fact("human_structural_review", None, AUTHORITY_MISSING, _STRUCTURAL,
                  _STRUCTURAL_SHA, "No genuine human structural review has been recorded."),
            _fact("formal_approval", None, AUTHORITY_MISSING, _STRUCTURAL,
                  _STRUCTURAL_SHA, "No formal engineering approval has been recorded."),
        ),
        checks=(
            _check("st2-architectural-reference", "Architectural reference found",
                   CHECK_RESOLVED,
                   "C-07.74 detail 74 and AC-02.03 label ST2; both are architectural.",
                   ("architectural_section", "architectural_location")),
            _check("st2-structural-design-basis", "Structural design basis", CHECK_PENDING,
                   "The architect references an engineer detail that was not found "
                   "in the inspected structural set.", ("structural_design_basis",)),
            _check("st2-structural-identity", "Structural member mark and section",
                   CHECK_BLOCKED,
                   "No structural mark/section locates the ST2 stringers.",
                   ("structural_member_mark",)),
            _check("st2-connection-design", "Stringer connection and support design",
                   CHECK_BLOCKED, "Not printed; not inferred.",
                   ("connection_design",)),
            _check("st2-human-review", "Human structural review", CHECK_PENDING,
                   "A clarification is not a human structural review.",
                   ("human_structural_review",)),
            _check("st2-formal-approval", "Formal engineer approval", CHECK_BLOCKED,
                   "Required before any fabrication release.", ("formal_approval",)),
            _check("st2-fabrication-release", "Fabrication release", CHECK_BLOCKED,
                   "Blocked: architectural 250PFC is not a structural design.",
                   ("formal_approval", "structural_design_basis", "connection_design",
                    "human_structural_review")),
        ),
        readiness=READINESS_AWAITING_ENGINEER,
        blockers=("structural design basis", "member mark/section", "connections",
                  "formal engineer approval"),
        conflicts=(),
    )
    detail31 = ComponentState(
        component_id="DETAIL31", mark="DETAIL 31",
        label="stair balustrade — S401 rev E",
        section="60x6 flat bar @100 CRS; 60x10 cap; 90x10 base",
        section_authority=AUTHORITY_AI_AWAITING_REVIEW,
        facts=(
            _fact("printed_components",
                  "60x6 flat @100 CRS; 60x10 cap; 90x10 base; M12 bolts; "
                  "6kN strap @600 CRS", AUTHORITY_AI_AWAITING_REVIEW,
                  _STRUCTURAL, _STRUCTURAL_SHA,
                  "Component sizes are printed. Quantities, lengths, hole "
                  "positions, grade and weld extents are not."),
            _fact("applicability", None, AUTHORITY_MISSING, _STRUCTURAL,
                  _STRUCTURAL_SHA,
                  "Detail 31 is keyed S102. It prints neither ST2 nor B14; the "
                  "title STAIR BALUSTRADE does not identify which stair."),
            _fact("quantities", None, AUTHORITY_MISSING, _STRUCTURAL,
                  _STRUCTURAL_SHA, "No component quantities are printed."),
            _fact("hole_bolts", None, AUTHORITY_MISSING, _STRUCTURAL,
                  _STRUCTURAL_SHA,
                  "M12 bolt size only; no grade, hole diameter, edge distance or positions."),
            _fact("steel_grade", None, AUTHORITY_MISSING, _STRUCTURAL,
                  _STRUCTURAL_SHA, "No steel grade is printed in the detail."),
            _fact("welds", None, AUTHORITY_MISSING, _STRUCTURAL,
                  _STRUCTURAL_SHA,
                  "S001 gives general standards, not a Detail 31 weld callout."),
            _fact("human_structural_review", None, AUTHORITY_MISSING, _STRUCTURAL,
                  _STRUCTURAL_SHA, "No genuine human structural review has been recorded."),
            _fact("formal_approval", None, AUTHORITY_MISSING, _STRUCTURAL,
                  _STRUCTURAL_SHA, "No formal engineering approval has been recorded."),
        ),
        checks=(
            _check("d31-printed-detail", "Printed detail located", CHECK_RESOLVED,
                   "S401 rev E page 12 prints Detail 31 at 1:10.", ("printed_components",)),
            _check("d31-applicability", "Applicability to a stair assembly", CHECK_PENDING,
                   "Not printed; must not be assumed from the title or proximity.",
                   ("applicability",)),
            _check("d31-dimensions", "Lengths, cut lengths and overall dimensions",
                   CHECK_BLOCKED, "Break lines; partial section.", ("quantities",)),
            _check("d31-holes-bolts", "Hole diameters, positions and bolt grade",
                   CHECK_BLOCKED, "M12 size only; no grade or positions.",
                   ("hole_bolts", "steel_grade")),
            _check("d31-welds", "Weld types, sizes and extents", CHECK_BLOCKED,
                   "No Detail 31 weld callout.", ("welds",)),
            _check("d31-human-review", "Genuine human review", CHECK_PENDING,
                   "Required before any fabrication release.",
                   ("human_structural_review",)),
            _check("d31-fabrication-release", "Fabrication release", CHECK_BLOCKED,
                   "Blocked: incomplete and applicability not established.",
                   ("formal_approval", "applicability", "quantities", "hole_bolts",
                    "steel_grade", "welds", "human_structural_review")),
        ),
        readiness=READINESS_AWAITING_ENGINEER,
        blockers=("applicability", "lengths/quantities", "holes/bolts/grade",
                  "welds", "formal approval"),
        conflicts=(),
    )
    resolved = (
        ResolvedItem(
            item_id="RESOLVED-B6-REPEATED-LABEL",
            component="B6",
            statement=(
                "The B6 mark is printed on S101 and S102, and both sheets' beam "
                "schedules print 250PFC. This is a repeated type designation, not "
                "a second section and not proof of a continuous physical member."),
            inputs=(
                "S101 rev F plan label B6", "S102 rev F plan label B6",
                "S101/S102/S103 beam schedule B6 = 250PFC"),
            method=(
                "Duplicate-label detection and repeated-representation "
                "reconciliation; the raw 200PFC capture remains preserved and "
                "pending review."),
            authority=AUTHORITY_AI_AWAITING_REVIEW,
            source_ids=(_STRUCTURAL,),
        ),
        ResolvedItem(
            item_id="RESOLVED-B14-NOT-ST2",
            component="B14",
            statement=(
                "B14(STRINGER) at numeric grids 5-6 is not the exterior ST2 "
                "stair at grid K / numeric grid 1-2: the printed locations are "
                "disjoint and the printed types differ (150UB18 vs 250PFC). No "
                "printed cross-reference links them."),
            inputs=(
                "S101 rev F B14(STRINGER) between grids 5 and 6",
                "AC-02.03 rev C ST2 exterior stair label at grid K",
                "C-07.74 rev B 250PFC stringers each side"),
            method=(
                "Cross-sheet grid-location and type reconciliation. The "
                "conclusion is derived; it is not a printed cross-reference and "
                "the underlying structural readings still await human review."),
            authority=AUTHORITY_DERIVED,
            source_ids=(_STRUCTURAL, _A1, _ARCH_A3),
        ),
    )
    return PreliminaryModel(
        project_id=project_id,
        components={"B6": b6, "B5": b5, "B14": b14, "ST2": st2,
                    "DETAIL31": detail31},
        resolved_items=resolved,
        statement=PROJECT_STATEMENT,
        updated_at=now,
        fabrication_release_count=0,
    )


def open_clarification_roles(
        clarifications: Iterable[Clarification] | Mapping[str, Clarification],
        ) -> dict[str, set[str]]:
    if isinstance(clarifications, Mapping):
        clarifications = clarifications.values()
    roles: dict[str, set[str]] = {}
    for clarification in clarifications:
        if clarification.status in (STATUS_ACCEPTED, STATUS_REJECTED,
                                    STATUS_SUPERSEDED, STATUS_CLOSED):
            continue
        roles.setdefault(clarification.component, set()).add(
            clarification.intended_role)
    return roles


def _has_current(fact: ModelFact | None) -> bool:
    return bool(fact and fact.state == "CURRENT" and fact.value not in (None, ""))


def _authority_rank(authority: str) -> int:
    return {
        AUTHORITY_MISSING: 0,
        AUTHORITY_AI_AWAITING_REVIEW: 1,
        AUTHORITY_SOURCE_SUPPORTED: 2,
        AUTHORITY_FABRICATOR_INTERPRETATION: 3,
        AUTHORITY_DESIGNER_CLARIFICATION: 4,
        AUTHORITY_ENGINEER_CONFIRMATION: 5,
        APPROVAL_AUTHORITY: 6,
    }.get(authority, 0)


def _recompute_check(check: ComponentCheck, component: ComponentState) -> ComponentCheck:
    if not check.depends_on:
        return check
    facts = [component.fact(fact_id) for fact_id in check.depends_on]
    if all(fact is not None and fact.state == "SUPERSEDED" for fact in facts):
        return dataclasses.replace(
            check, state=CHECK_BLOCKED,
            detail="The source revision changed; the earlier decision is superseded.")
    if check.check_id.endswith("fabrication-release"):
        return dataclasses.replace(check, state=CHECK_BLOCKED)
    if check.check_id.endswith("formal-approval") or check.check_id.endswith(
            "formal-engineer-approval"):
        return dataclasses.replace(check, state=CHECK_BLOCKED)
    if check.state == CHECK_RESOLVED:
        return check
    if all(_has_current(fact) for fact in facts):
        return dataclasses.replace(
            check, state=CHECK_RESOLVED,
            detail="Resolved by the current recorded value; not an approval.")
    if any(fact is not None and fact.state == "CURRENT" and
           _authority_rank(fact.authority) >= 3 for fact in facts):
        return dataclasses.replace(
            check, state=CHECK_PENDING,
            detail="Partially resolved; the remaining information is still required.")
    return check


def _readiness(component: ComponentState, roles: set[str]) -> str:
    if component.conflicts:
        return READINESS_CONFLICTED
    if any(fact.state == "SUPERSEDED" for fact in component.facts):
        return READINESS_BLOCKED
    # No operation in H10 can produce this state. It is checked explicitly so a
    # future change cannot slip past it silently.
    if any(fact.authority == APPROVAL_AUTHORITY and _has_current(fact)
           for fact in component.facts):
        return READINESS_APPROVED
    if any(check.check_id.endswith("fabrication-release") and
           check.state == CHECK_RESOLVED for check in component.checks):
        # Defensive: a release check can never be resolved without approval.
        return READINESS_BLOCKED
    if ROLE_FABRICATOR in roles:
        return READINESS_AWAITING_FABRICATOR
    if ROLE_ENGINEER in roles or ROLE_DESIGNER in roles:
        return READINESS_AWAITING_ENGINEER
    open_checks = [
        check for check in component.checks
        if not check.check_id.endswith("fabrication-release")
        and not check.check_id.endswith("formal-approval")
        and not check.check_id.endswith("formal-engineer-approval")
        and check.state != CHECK_RESOLVED
    ]
    if not open_checks:
        return READINESS_AWAITING_FORMAL_APPROVAL
    # Source-supported identity exists; the remaining engineering information
    # is still required. The model may be used for preliminary review-only work.
    return READINESS_AWAITING_ENGINEER


def recompute(model: PreliminaryModel,
              clarifications: Sequence[Clarification] | Mapping[str, Clarification],
              ) -> PreliminaryModel:
    if isinstance(clarifications, Mapping):
        clarifications = tuple(clarifications.values())
    roles = open_clarification_roles(clarifications)
    components: dict[str, ComponentState] = {}
    for component_id, component in model.components.items():
        checks = tuple(_recompute_check(check, component)
                       for check in component.checks)
        updated = dataclasses.replace(
            component, checks=checks,
            readiness=_readiness(component, roles.get(component_id, set())),
            fabrication_ready=False, review_only=True)
        components[component_id] = updated
    return dataclasses.replace(model, components=components)


def component_snapshot(component: ComponentState) -> dict[str, Any]:
    return {
        "component_id": component.component_id,
        "readiness": component.readiness,
        "fabrication_ready": component.fabrication_ready,
        "facts": {fact.fact_id: {
            "value": fact.value, "authority": fact.authority, "state": fact.state}
            for fact in component.facts},
        "checks": {check.check_id: check.state for check in component.checks},
        "conflicts": list(component.conflicts),
    }


def apply_option_to_model(
        model: PreliminaryModel, clarification: Clarification,
        option: ResponseOption, decision_id: str, now: str,
        ) -> tuple[PreliminaryModel, dict[str, Any], dict[str, Any], tuple[str, ...]]:
    """Apply one accepted option to the PRELIMINARY model.

    Returns (model, before, after, invalidated_check_ids). It does not approve
    anything; the option's authority is recorded verbatim.
    """
    component = model.components.get(clarification.component)
    if component is None:
        return model, {}, {}, ()
    before = component_snapshot(component)
    applies = dict(option.applies_value or {})
    fact_id = applies.get("fact_id")
    if not fact_id:
        after = component_snapshot(component)
        return model, before, after, ()
    value = applies.get("value")
    authority = str(applies.get("authority") or option.authority_state)
    if authority == APPROVAL_AUTHORITY:
        # Defensive: a response can never create formal approval.
        authority = AUTHORITY_ENGINEER_CONFIRMATION
    old = component.fact(str(fact_id))
    new_fact = ModelFact(
        fact_id=str(fact_id),
        value=value,
        authority=authority,
        source_id=clarification.source_id,
        source_sha256=clarification.source_sha256,
        updated_by_decision=decision_id,
        previous_value=old.value if old else None,
        previous_authority=old.authority if old else None,
        state="CURRENT",
        detail=(
            f"Recorded by {option.label!r} from a "
            f"{clarification.intended_role.lower()} response. "
            "Preliminary-model update only; not an approval."),
    )
    facts = tuple(new_fact if fact.fact_id == fact_id else fact
                  for fact in component.facts)
    updated = dataclasses.replace(component, facts=facts)
    checks = tuple(_recompute_check(check, updated) for check in updated.checks)
    updated = dataclasses.replace(updated, checks=checks)
    invalidated = tuple(
        check.check_id for check in checks
        if fact_id in check.depends_on)
    components = dict(model.components)
    components[clarification.component] = updated
    model = dataclasses.replace(model, components=components, updated_at=now)
    model = recompute(model, ())
    after = component_snapshot(model.components[clarification.component])
    return model, before, after, invalidated


def supersede_decision_in_model(
        model: PreliminaryModel, component_id: str, decision_id: str,
        now: str) -> tuple[PreliminaryModel, tuple[str, ...]]:
    """Revert facts a superseded decision wrote, preserving the prior value."""
    component = model.components.get(component_id)
    if component is None:
        return model, ()
    changed: list[str] = []
    facts: list[ModelFact] = []
    for fact in component.facts:
        if fact.updated_by_decision == decision_id and fact.state == "CURRENT":
            changed.append(fact.fact_id)
            facts.append(dataclasses.replace(
                fact,
                value=fact.previous_value,
                authority=fact.previous_authority or AUTHORITY_MISSING,
                state="SUPERSEDED",
                detail=("The recorded source revision changed. The earlier "
                        "decision is preserved in the history; this fact is "
                        "reverted to its pre-decision value."),
            ))
        else:
            facts.append(fact)
    if not changed:
        return model, ()
    updated = dataclasses.replace(component, facts=tuple(facts))
    checks = tuple(_recompute_check(check, updated) for check in updated.checks)
    updated = dataclasses.replace(updated, checks=checks,
                                  readiness=READINESS_BLOCKED)
    components = dict(model.components)
    components[component_id] = updated
    return dataclasses.replace(model, components=components, updated_at=now), tuple(changed)
