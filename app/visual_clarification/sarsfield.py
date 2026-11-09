"""M1.56H10 — the real Sarsfield clarification set.

Five questions, each grounded in crops the H10 evidence pack verified:

    B6   same continuous member or separate members?      fabricator
    B5   continuous across the stair void or interrupted?  fabricator
    B14  detail 70 or detail 73 internal stair?            fabricator
    ST2  what is the structural design basis?              engineer
    D31  which stair is the balustrade for?                designer

None of them asks for information the source already prints. None of them
offers an answer that would be an engineering approval. The fabricator
questions say, in the interface, that a fabrication interpretation is not a
structural design approval; the engineering questions say that a clarification
is not a formal approval.
"""
from __future__ import annotations

import dataclasses
from collections.abc import Sequence

from app.visual_clarification.domain import (
    AUTHORITY_DESIGNER_CLARIFICATION,
    AUTHORITY_ENGINEER_CONFIRMATION,
    AUTHORITY_FABRICATOR_INTERPRETATION,
    AUTHORITY_MISSING,
    AUTHORITY_REFERRAL,
    CATEGORY_2,
    CATEGORY_3,
    RESPONSE_ADD_COMMENT,
    RESPONSE_CONFIRM,
    RESPONSE_NEED_FURTHER_INFORMATION,
    RESPONSE_NOT_SURE,
    RESPONSE_PROVIDE_DESIGN,
    RESPONSE_REFER_TO_ENGINEER,
    RESPONSE_REJECT_INTERPRETATION,
    RESPONSE_SELECT_ALTERNATIVE,
    ROLE_DESIGNER,
    ROLE_ENGINEER,
    ROLE_FABRICATOR,
    ResponseOption,
)
from app.visual_clarification.evidence import EvidencePack

__all__ = ["Blueprint", "build_blueprints", "SARSFIELD_BLUEPRINT_KEYS"]

SARSFIELD_BLUEPRINT_KEYS = (
    "sarsfield:B6:physical-arrangement",
    "sarsfield:B5:plan-continuity",
    "sarsfield:B14:stair-assignment",
    "sarsfield:ST2:structural-design-basis",
    "sarsfield:DETAIL31:applicability",
)


@dataclasses.dataclass(frozen=True, slots=True)
class Blueprint:
    subject_key: str
    component: str
    title: str
    question: str
    why: str
    category: str
    intended_role: str
    allowed_roles: tuple[str, ...]
    evidence_ids: tuple[str, ...]
    interpretation: str
    information_needed: str
    options: tuple[ResponseOption, ...]
    downstream_impact: str
    source_id: str
    source_sha256: str
    revision: str
    suggested_option_id: str | None = None
    conflict_status: str = "NONE"


def _source(pack: EvidencePack, evidence_id: str) -> tuple[str, str, str]:
    ref = pack.ref(evidence_id)
    return ref.source_id, ref.source_sha256, ref.revision


def _not_sure(option_id: str = "NOT-SURE-ENGINEER") -> ResponseOption:
    return ResponseOption(
        option_id=option_id,
        label="Not sure — route to engineer",
        response_kind=RESPONSE_REFER_TO_ENGINEER,
        description=(
            "SteelSpec records that this cannot be resolved by the recipient "
            "and routes the same evidence to an engineer. It does not create a "
            "second duplicate question."),
        authority_state=AUTHORITY_REFERRAL,
        is_not_sure=True,
        requires_engineer_referral=True,
        refers_to_role=ROLE_ENGINEER,
    )


def build_blueprints(pack: EvidencePack) -> tuple[Blueprint, ...]:
    s6_id, s6_sha, s6_rev = _source(pack, "B6-S101-PLAN")
    b5_id, b5_sha, b5_rev = _source(pack, "B5-S102-PLAN")
    b14_id, b14_sha, b14_rev = _source(pack, "B14-S101-LABEL")
    st2_id, st2_sha, st2_rev = _source(pack, "ST2-ARCH-STRINGERS")
    d31_id, d31_sha, d31_rev = _source(pack, "D31-OVERALL")

    b6 = Blueprint(
        subject_key="sarsfield:B6:physical-arrangement",
        component="B6",
        title="B6 — same physical member, or separate members?",
        question=(
            "The B6 mark is printed on S101 (upper-right framing) and again on "
            "S102 (lower-left roof band). Are these labels describing one "
            "continuous physical member, or separate physical members of the "
            "same type?"),
        why=(
            "A member mark is a type designation, not a physical instance. The "
            "two printed labels do not prove continuity or quantity, and the "
            "answer changes how the member is cut and how many connections it "
            "needs."),
        category=CATEGORY_2,
        intended_role=ROLE_FABRICATOR,
        allowed_roles=(ROLE_FABRICATOR,),
        evidence_ids=(
            "B6-S101-CONTEXT", "B6-S102-CONTEXT",
            "B6-S101-PLAN", "B6-S102-PLAN",
            "B6-S101-SECTION", "B6-S102-SECTION"),
        interpretation=(
            "SteelSpec reads B6 = 250PFC in the S101, S102 and S103 beam "
            "schedules, and finds B6 plan labels on S101 and S102. It does not "
            "infer one physical member from a repeated mark. An earlier raw "
            "200PFC capture is preserved against the printed 250PFC and remains "
            "pending review."),
        information_needed=(
            "Which physical arrangement matches the intended fabrication: one "
            "continuous member or separate members."),
        options=(
            ResponseOption(
                option_id="SAME-CONTINUOUS",
                label="Same continuous member",
                response_kind=RESPONSE_CONFIRM,
                description="The two labels refer to one member running continuously.",
                authority_state=AUTHORITY_FABRICATOR_INTERPRETATION,
                applies_value={"fact_id": "physical_arrangement",
                               "value": "SAME_CONTINUOUS_MEMBER"},
            ),
            ResponseOption(
                option_id="SEPARATE-MEMBERS",
                label="Separate members",
                response_kind=RESPONSE_SELECT_ALTERNATIVE,
                description="The labels refer to separate physical members of the same type.",
                authority_state=AUTHORITY_FABRICATOR_INTERPRETATION,
                applies_value={"fact_id": "physical_arrangement",
                               "value": "SEPARATE_MEMBERS"},
            ),
            _not_sure(),
        ),
        downstream_impact=(
            "B6 member length/continuity and connection count. No other member "
            "is affected. Fabrication release remains blocked."),
        source_id=s6_id,
        source_sha256=s6_sha,
        revision=s6_rev,
    )

    b5 = Blueprint(
        subject_key="sarsfield:B5:plan-continuity",
        component="B5",
        title="B5 — continuous across the stair void, or interrupted?",
        question=(
            "On the S102 upper-level plan, B5 sits beside the stair void. Does "
            "the printed beam line continue across the opening, or is B5 "
            "interrupted at the void?"),
        why=(
            "B5 has one printed plan label and no printed length. Continuity "
            "changes the cut length and the number of connections, but the "
            "drawing alone does not state the physical arrangement."),
        category=CATEGORY_2,
        intended_role=ROLE_FABRICATOR,
        allowed_roles=(ROLE_FABRICATOR,),
        evidence_ids=("B5-S102-PLAN", "B5-S102-SECTION"),
        interpretation=(
            "SteelSpec reads B5 = 250UB31 in all three schedules, with one plan "
            "label on S102 beside the stair void; S101 and S103 print B5 only "
            "in the schedule. It does not infer the line's continuity."),
        information_needed=(
            "Whether the physical beam is continuous across the void or is made "
            "from separate members."),
        options=(
            ResponseOption(
                option_id="CONTINUOUS-ACROSS-VOID",
                label="Continuous across the opening",
                response_kind=RESPONSE_CONFIRM,
                description="One beam runs across the stair void.",
                authority_state=AUTHORITY_FABRICATOR_INTERPRETATION,
                applies_value={"fact_id": "plan_continuity",
                               "value": "CONTINUOUS_ACROSS_VOID"},
            ),
            ResponseOption(
                option_id="INTERRUPTED-AT-VOID",
                label="Interrupted at the void",
                response_kind=RESPONSE_SELECT_ALTERNATIVE,
                description="B5 is made from separate members either side of the opening.",
                authority_state=AUTHORITY_FABRICATOR_INTERPRETATION,
                applies_value={"fact_id": "plan_continuity",
                               "value": "INTERRUPTED_AT_VOID"},
            ),
            _not_sure(),
        ),
        downstream_impact=(
            "B5 cut length and connection count. No other member is affected. "
            "Fabrication release remains blocked."),
        source_id=b5_id,
        source_sha256=b5_sha,
        revision=b5_rev,
    )

    b14 = Blueprint(
        subject_key="sarsfield:B14:stair-assignment",
        component="B14",
        title="B14 — detail 70 or detail 73 internal stair?",
        question=(
            "B14(STRINGER) is printed between numeric grids 5 and 6. Which "
            "internal stair does it belong to: detail 70 (secondary private "
            "stair) or detail 73 (main private stair)?"),
        why=(
            "The printed location is in the internal ST1 zone, but no drawing "
            "prints a cross-reference from B14 to either stair detail. A "
            "fabricator can help identify the intended assembly; that does not "
            "confirm the structural design."),
        category=CATEGORY_2,
        intended_role=ROLE_FABRICATOR,
        allowed_roles=(ROLE_FABRICATOR,),
        evidence_ids=(
            "B14-S101-LABEL", "B14-S101-LOCATION", "B14-GRID-5", "B14-GRID-6",
            "ST1-D70-TYPE", "ST1-D73-TYPE"),
        interpretation=(
            "SteelSpec reads B14 = 150UB18 and the printed role STRINGER at "
            "grids 5-6. It established that B14 is not the exterior ST2 stair "
            "(disjoint location and different type), but it cannot assign B14 "
            "to detail 70 or 73 without a printed cross-reference."),
        information_needed=(
            "The intended internal stair assembly. A comment can explain any "
            "site evidence that supports the choice."),
        options=(
            ResponseOption(
                option_id="DETAIL-70-SECONDARY",
                label="Detail 70 — secondary private stair",
                response_kind=RESPONSE_SELECT_ALTERNATIVE,
                description="B14 belongs to the C-07.70 secondary internal stair.",
                authority_state=AUTHORITY_FABRICATOR_INTERPRETATION,
                applies_value={"fact_id": "assembly_assignment",
                               "value": "DETAIL_70_SECONDARY_ST1"},
            ),
            ResponseOption(
                option_id="DETAIL-73-MAIN",
                label="Detail 73 — main private stair",
                response_kind=RESPONSE_SELECT_ALTERNATIVE,
                description="B14 belongs to the C-07.73 main internal stair.",
                authority_state=AUTHORITY_FABRICATOR_INTERPRETATION,
                applies_value={"fact_id": "assembly_assignment",
                               "value": "DETAIL_73_MAIN_ST1"},
            ),
            ResponseOption(
                option_id="OTHER-INTERNAL-STAIR",
                label="Neither — a different internal stair",
                response_kind=RESPONSE_ADD_COMMENT,
                description="State the intended assembly in the comment.",
                authority_state=AUTHORITY_FABRICATOR_INTERPRETATION,
                applies_value={"fact_id": "assembly_assignment",
                               "value": "OTHER_INTERNAL_STAIR"},
                requires_free_text=True,
            ),
            _not_sure(),
        ),
        downstream_impact=(
            "B14 stair association, member length/cut and stringer connection. "
            "No other member is affected. Fabrication release remains blocked."),
        source_id=b14_id,
        source_sha256=b14_sha,
        revision=b14_rev,
    )

    st2 = Blueprint(
        subject_key="sarsfield:ST2:structural-design-basis",
        component="ST2",
        title="ST2 — what is the structural design basis for the stringers?",
        question=(
            "The architect's C-07.74 detail 74 specifies 250PFC stringers each "
            "side for the exterior ST2 stair, but no structural member mark, "
            "section or connection for ST2 was located on S100, S101, S102, "
            "S103 or S401. Please provide the structural design basis for the "
            "ST2 stringers, or confirm which document governs them."),
        why=(
            "An architectural note is not a structural member design. Without a "
            "structural basis, the stringers cannot be sized, connected or "
            "fabricated, and SteelSpec will not treat 250PFC as a structural "
            "mark by appearance."),
        category=CATEGORY_3,
        intended_role=ROLE_ENGINEER,
        allowed_roles=(ROLE_ENGINEER,),
        evidence_ids=(
            "ST2-ARCH-LABEL", "ST2-ARCH-STRINGERS", "ST2-ARCH-GRID-K",
            "ST2-STRUCT-D21", "ST2-STRUCT-D30", "ST2-STRUCT-S101-IDENTITY"),
        interpretation=(
            "ST2 is architectural-only in the inspected set: AC-02.03 labels "
            "the exterior stair at grid K, and C-07.74 detail 74 prints 250PFC "
            "stringers each side. The nearest structural 250PFC details (S401 "
            "21 and 30) print no member mark. SteelSpec does not assign either "
            "detail to ST2."),
        information_needed=(
            "The structural member mark/section, steel grade, connection and "
            "support design, or the governing structural detail. A written "
            "response is required for a design basis."),
        options=(
            ResponseOption(
                option_id="PROVIDE-STRUCTURAL-DESIGN",
                label="Provide the structural design basis",
                response_kind=RESPONSE_PROVIDE_DESIGN,
                description=(
                    "State the member, grade and connection/support basis in the "
                    "comment. Recorded as an engineer clarification, not a formal "
                    "approval."),
                authority_state=AUTHORITY_ENGINEER_CONFIRMATION,
                applies_value={"fact_id": "structural_design_basis",
                               "value": "ENGINEER_PROVIDED_DESIGN_BASIS"},
                requires_free_text=True,
            ),
            ResponseOption(
                option_id="CONFIRM-ARCHITECTURAL-NOTE",
                label="Confirm the architectural 250PFC note governs",
                response_kind=RESPONSE_CONFIRM,
                description=(
                    "Record the engineer's confirmation that C-07.74's 250PFC "
                    "note is the design basis. This is a clarification, not a "
                    "formal approval."),
                authority_state=AUTHORITY_ENGINEER_CONFIRMATION,
                applies_value={"fact_id": "structural_design_basis",
                               "value": "ARCHITECTURAL_250PFC_CONFIRMED_BY_ENGINEER"},
            ),
            ResponseOption(
                option_id="REFER-BACK-TO-DESIGNER",
                label="Refer back to the architect / designer",
                response_kind=RESPONSE_REFER_TO_ENGINEER,
                description="The engineer cannot answer without the designer's input.",
                authority_state=AUTHORITY_REFERRAL,
                refers_to_role=ROLE_DESIGNER,
            ),
            ResponseOption(
                option_id="ST2-NEED-INFO",
                label="Need further information",
                response_kind=RESPONSE_NEED_FURTHER_INFORMATION,
                description="State what is missing in the comment.",
                authority_state=AUTHORITY_REFERRAL,
            ),
            ResponseOption(
                option_id="ST2-REJECT",
                label="Reject SteelSpec's interpretation",
                response_kind=RESPONSE_REJECT_INTERPRETATION,
                description="Dispute the reading that no structural design exists.",
                authority_state=AUTHORITY_REFERRAL,
            ),
        ),
        downstream_impact=(
            "ST2 stringer design, connections, supports and fabrication release. "
            "ST2 remains blocked for fabrication even after a clarification."),
        source_id=st2_id,
        source_sha256=st2_sha,
        revision=st2_rev,
    )

    detail31 = Blueprint(
        subject_key="sarsfield:DETAIL31:applicability",
        component="DETAIL31",
        title="Detail 31 — which stair is this balustrade for?",
        question=(
            "S401 Detail 31 is a stair balustrade keyed to S102. It prints "
            "neither ST2 nor B14, and its title does not identify the stair. "
            "Which stair or location is this balustrade intended for?"),
        why=(
            "Applicability is not printed. Assigning the detail to ST2 or B14 "
            "because it looks like a stair balustrade, or because it is near a "
            "stair on S102, would invent a relationship the drawing does not "
            "state."),
        category=CATEGORY_3,
        intended_role=ROLE_DESIGNER,
        allowed_roles=(ROLE_DESIGNER, ROLE_ENGINEER),
        evidence_ids=(
            "D31-OVERALL", "D31-TOP", "D31-ADJACENT-NOTES", "D31-S001-NOTES",
            "S102-STAIR-CONTEXT"),
        interpretation=(
            "SteelSpec reads a printed balustrade detail: 60x6 flat bar at 100 "
            "CRS, 60x10 cap, 90x10 base item, M12 bolts and a 6kN strap at 600 "
            "CRS. Lengths, quantities, hole positions, steel grade and specific "
            "welds are not printed. The detail is keyed S102, but its "
            "applicability is not established."),
        information_needed=(
            "The intended stair/assembly, plus any missing dimensions, "
            "quantities, hole/bolt schedule, steel grade and weld callouts that "
            "the designer can supply. A written response is required when "
            "choosing 'applies elsewhere'."),
        options=(
            ResponseOption(
                option_id="APPLIES-ST2",
                label="Applies to ST2 — exterior stair",
                response_kind=RESPONSE_SELECT_ALTERNATIVE,
                description=(
                    "Assign Detail 31 to the exterior ST2 stair. This conflicts "
                    "with the printed evidence: the detail does not reference ST2."),
                authority_state=AUTHORITY_DESIGNER_CLARIFICATION,
                applies_value={"fact_id": "applicability", "value": "ST2_EXTERIOR"},
                conflicts_with_evidence=(
                    "DETAIL31-PRINTS-NO-ST2",
                    "ST2-IS-EXTERIOR-OPEN-RISER"),
                warning=(
                    "This conflicts with the printed evidence. SteelSpec will "
                    "preserve both values and require engineer review; it will "
                    "not apply the assignment silently."),
            ),
            ResponseOption(
                option_id="APPLIES-B14-INTERNAL",
                label="Applies to the B14 internal stair",
                response_kind=RESPONSE_SELECT_ALTERNATIVE,
                description=(
                    "Assign Detail 31 to the internal B14 stair. This conflicts "
                    "with the printed evidence: the detail does not reference B14."),
                authority_state=AUTHORITY_DESIGNER_CLARIFICATION,
                applies_value={"fact_id": "applicability", "value": "B14_INTERNAL"},
                conflicts_with_evidence=("DETAIL31-PRINTS-NO-B14",),
                warning=(
                    "This conflicts with the printed evidence. SteelSpec will "
                    "preserve both values and require engineer review; it will "
                    "not apply the assignment silently."),
            ),
            ResponseOption(
                option_id="APPLIES-ELSEWHERE",
                label="Applies elsewhere — state where",
                response_kind=RESPONSE_ADD_COMMENT,
                description="Describe the intended stair or location in the comment.",
                authority_state=AUTHORITY_DESIGNER_CLARIFICATION,
                applies_value={"fact_id": "applicability", "value": "OTHER_LOCATION"},
                requires_free_text=True,
            ),
            ResponseOption(
                option_id="APPLICABILITY-NOT-ESTABLISHED",
                label="Cannot be established from these documents",
                response_kind=RESPONSE_NEED_FURTHER_INFORMATION,
                description="The available drawings do not identify the intended stair.",
                authority_state=AUTHORITY_REFERRAL,
            ),
            ResponseOption(
                option_id="D31-REFER-ENGINEER",
                label="Refer to engineer",
                response_kind=RESPONSE_REFER_TO_ENGINEER,
                description="Route the applicability question to an engineer.",
                authority_state=AUTHORITY_REFERRAL,
                refers_to_role=ROLE_ENGINEER,
            ),
        ),
        downstream_impact=(
            "Detail 31 applicability and every downstream component size, "
            "quantity, hole, bolt, grade and weld check. Fabrication release "
            "remains blocked."),
        source_id=d31_id,
        source_sha256=d31_sha,
        revision=d31_rev,
    )
    return (b6, b5, b14, st2, detail31)
