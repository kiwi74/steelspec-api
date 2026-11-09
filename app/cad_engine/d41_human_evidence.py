"""M1.36 - D41 human evidence update and fabrication decision analysis.

WHAT THIS MILESTONE DOES
=======================
This module records the information Blair supplied on 2026-11-01 about
S402 Detail 41 (the D41 connection) and separates it into layers that the
SteelSpec evidence model must never blend:

1. STRUCTURAL_DRAWING_SPECIFICATION - what S402 actually prints, plus values
   derived from its explicit dimension chains.
2. HUMAN_CONFIRMED_INTERPRETATION - statements supplied by a named human
   source.  These are evidence about the drawing, not drawing text.
3. APPROVED_FABRICATION_DRAWING_INFORMATION - what FABS 010 represents.  Blair
   confirms FABS 010 represents the approved engineering design, while also
   stating that it contains fabrication decisions not explicitly shown on the
   structural drawings.  That statement is recorded as an authority statement;
   it is not permission to promote every FABS 010 value to design authority.
4. FABRICATION_CONVENTION_OR_RULE - the CURRENT user clarification (a general
   +4 mm structural connection hole allowance), beside the HISTORICAL Blair
   statement it supersedes (+2 mm normal, +4 mm masonry-only exception).  A
   convention is not a project value and is not applied automatically.
5. MISSING_FABRICATION_GEOMETRY - geometry that is still not available.
6. ENGINEERING_OR_DRAFTING_DECISION_REQUIRED - what a human must still decide.

WHAT THIS MODULE REFUSES
========================
* It does not invent hole diameters, cleat outlines, hole positions, bolt
  positions, a steel grade or a unit assertion.
* It does not apply either hole allowance to D41 merely because FABS 010
  prints 20 mm holes.  It records the arithmetic consistency as an observation
  and leaves the substrate, hole type, governing specification, engineering
  requirement and design value unresolved.
* It does not mark D41 fabrication-ready or engineering-approved.
* It does not delete the prior C3-C5 B14 location reading.  That reading is
  preserved as SUPERSEDED_PRESERVED and the correction is recorded beside it.

The model is deterministic.  ``build_model`` takes an optional timestamp and
``validate_model`` refuses any promotion that the evidence does not support.
"""
from __future__ import annotations

import copy
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

SCHEMA = "steelspec-d41-human-evidence-1"
VERSION = "1.0.0"
MILESTONE = "M1.36"
VERDICT = "EVIDENCE_UPDATED_FABRICATION_STILL_BLOCKED"

SUBJECT = {
    "component_id": "FC-S402-D41-PLATES-02",
    "detail_id": "S402-D41",
    "sheet": "S402",
    "revision": "B",
    "page": 13,
    "designation": "10mm PL",
}

# ---------------------------------------------------------------------------
# Pinned inputs.  These are identities, not conclusions.  A changed input is a
# provenance failure and must stop the build rather than silently re-baseline.
# ---------------------------------------------------------------------------
SOURCE_PINS = {
    "structural_design_set": {
        "document_id": "DOC-01",
        "document": "38958_60 Sarsfield Structural drawings.pdf",
        "path": "/Users/chad/sarsfield-source/38958_60 Sarsfield Structural drawings.pdf",
        "sha256": "2c46c0da17574e788c0160e84085146f7312eaa4deb914fd2108a381a680deb7",
        "sheet": "S402",
        "revision": "B",
        "page": 13,
        "detail": "DETAIL 41",
    },
    "fabs_010": {
        "document_id": "DOC-03",
        "document": "FABS.pdf",
        "path": "/Users/chad/sarsfield-source/FABS.pdf",
        "sha256": "cd301684f04c6f4b67d90c0571006e9759d4393f6eda65ec131bf3953b5beb7a",
        "page": 10,
        "sheet": "010",
        "revision": "2",
        "issue": "ISSUED FOR FABRICATION 30/04/18",
    },
    "m1_32_geometry_reassessment": {
        "path": "/tmp/m1_32/d41_geometry_reassessment.json",
        "sha256": "c072340e515503ed5898c1814cd4ae8b30c43cee04a61ddfa32719a9ed803a29",
    },
    "m1_32_document_authority_register": {
        "path": "/tmp/m1_32/document_authority_register.json",
        "sha256": "f779c5037b80d827b4fa8bbb45d77fbfc2e90d6c977bf97be38040b2a47568d9",
    },
    "m1_33_current_evidence_status": {
        "path": "/tmp/m1_33/current_evidence_status.json",
        "sha256": "8bef991ae82104a3baca90f044760a6561c5ca2ed5eb3bc16b0697a0d7c43e8b",
    },
    "m1_33_seven_item_comparison": {
        "path": "/tmp/m1_33/d41_seven_item_comparison.json",
        "sha256": "e620e2a147f6bd3e5759a8c22d6a3b4a7388b702e97b4e667c320fbf93ef8a0a",
    },
    "m1_33_generation_template": {
        "path": "/tmp/m1_33/d41_generation_template.json",
        "sha256": "38852711f8a3960769c97b7ab9632600a1fe2a31718b4b4ada0ea3ecc218d9b7",
    },
    "m1_33_final_report": {
        "path": "/tmp/m1_33/final_report.json",
        "sha256": "a28eaba6241c31ffa08b22ac2e459e54115827c6137bd06ee7254b19a6432cfa",
    },
    "m1_33_evidence_input_schema": {
        "path": "/tmp/m1_33/evidence_input_schema.json",
        "sha256": "d9beb01d77691fc7119db58f1e90cbf2b0541147590a61c1aa18a283d9212281",
    },
}

# ---------------------------------------------------------------------------
# Information source
# ---------------------------------------------------------------------------
INFORMATION_SOURCE = {
    "source_id": "SRC-BLAIR-2026-11-01",
    "name": "Blair",
    "date": "2026-11-01",
    "channel": "Direct human confirmation supplied for the M1.36 milestone brief",
    "signed_engineering_confirmation": False,
    "design_authority": False,
    "evidence_class": "HUMAN_CONFIRMATION",
    "statement": (
        "Blair supplied the confirmations recorded here. They are human-supplied "
        "evidence about the drawing, not original drawing text, not a signed "
        "engineering confirmation and not engineering approval."
    ),
}

# ---------------------------------------------------------------------------
# Layer vocabulary
# ---------------------------------------------------------------------------
CLASSIFICATIONS = (
    "STRUCTURAL_DRAWING_SPECIFICATION",
    "HUMAN_CONFIRMED_INTERPRETATION",
    "APPROVED_FABRICATION_DRAWING_INFORMATION",
    "FABRICATION_CONVENTION_OR_RULE",
    "MISSING_FABRICATION_GEOMETRY",
    "ENGINEERING_OR_DRAFTING_DECISION_REQUIRED",
)

RESOLUTIONS = (
    "CONFIRMED_DIRECT",
    "CONFIRMED_DIRECT_AND_HUMAN",
    "CONFIRMED_BY_HUMAN",
    "DERIVED",
    "DERIVED_AND_HUMAN_CONFIRMED",
    "HUMAN_CORRECTED",
    "MISSING",
    "UNRESOLVED",
    "REQUIRED_APPROVAL",
)

FABS_ROLES = (
    "CONSISTENT_WITH_S402_DESIGN_REPRESENTATION",
    "REPRESENTED_IN_FABS_010_NOT_EXPLICIT_ON_S402_UNCLASSIFIED",
    "FABRICATION_BOOKKEEPING_HUMAN_CONFIRMED",
    "FABRICATION_CONVENTION_OR_PRACTICE",
    "NOT_PRESENT",
    "NOT_APPLICABLE",
)

FABS_VALUE_CLASSIFICATIONS = (
    "APPROVED_DESIGN_REPRESENTATION_CONSISTENT_WITH_S402",
    "NOT_EXPLICIT_ON_S402_UNCLASSIFIED_DESIGN_OR_FABRICATION_DECISION",
    "FABRICATION_CONVENTION_OR_PRACTICE_NOT_EXPLICIT_ON_S402",
    "FABRICATION_BOOKKEEPING_HUMAN_CONFIRMED",
)

# ---------------------------------------------------------------------------
# Human-confirmation register
# ---------------------------------------------------------------------------
HUMAN_CONFIRMATIONS = (
    {
        "confirmation_id": "HC-01",
        "topic": "plate_dimensions",
        "statement": "Plate dimensions are 350 x 250 x 10 mm.",
        "value": {"width_mm": 350, "height_mm": 250, "thickness_mm": 10},
        "unit": "mm",
        "scope": "D41",
        "classification": "HUMAN_CONFIRMED_INTERPRETATION",
        "affects": ["D41-F01", "D41-F02", "D41-F03"],
        "note": "Confirms the plate outline already derived from S402's explicit dimension chain (170+150+30 and 40+170+40) and the direct '10mm PL' text.",
    },
    {
        "confirmation_id": "HC-02",
        "topic": "bolt_designation",
        "statement": "The bolt designation is M16.",
        "value": "M16",
        "unit": None,
        "scope": "D41",
        "classification": "HUMAN_CONFIRMED_INTERPRETATION",
        "affects": ["D41-F04"],
        "note": "M16 is a bolt/anchor designation. It is not a hole diameter; see HC-18.",
    },
    {
        "confirmation_id": "HC-03",
        "topic": "cleat_thickness",
        "statement": "The cleat thickness is 10 mm.",
        "value": 10,
        "unit": "mm",
        "scope": "D41",
        "classification": "HUMAN_CONFIRMED_INTERPRETATION",
        "affects": ["D41-F05"],
        "note": "Consistent with the S402 text '10mm WEB CLEAT'. The outline and hole positions are not shown (HC-04, HC-05).",
    },
    {
        "confirmation_id": "HC-04",
        "topic": "cleat_outline",
        "statement": "The cleat outline dimensions are not shown.",
        "value": None,
        "unit": None,
        "scope": "D41",
        "classification": "MISSING_FABRICATION_GEOMETRY",
        "affects": ["D41-F13"],
        "note": "A negative confirmation: it establishes that the design drawing does not carry a cleat outline. It does not supply one.",
    },
    {
        "confirmation_id": "HC-05",
        "topic": "cleat_hole_positions",
        "statement": "The cleat hole positions are not shown.",
        "value": None,
        "unit": None,
        "scope": "D41",
        "classification": "MISSING_FABRICATION_GEOMETRY",
        "affects": ["D41-F14"],
        "note": "A negative confirmation. FABS 010 section A-A is not thereby promoted to a design value.",
    },
    {
        "confirmation_id": "HC-06",
        "topic": "bolt_positions",
        "statement": "The bolt positions are not shown.",
        "value": None,
        "unit": None,
        "scope": "D41",
        "classification": "MISSING_FABRICATION_GEOMETRY",
        "affects": ["D41-F15"],
        "note": "A negative confirmation. The two M16 bolt symbols in S402 carry no dimensions.",
    },
    {
        "confirmation_id": "HC-07",
        "topic": "weld_specification",
        "statement": "The weld specification is 6 mm.",
        "value": 6,
        "unit": "mm",
        "scope": "D41",
        "classification": "HUMAN_CONFIRMED_INTERPRETATION",
        "affects": ["D41-F06"],
        "note": "Consistent with the S402 size-6 fillet/all-around symbol and S001 STEELWORK note 4. The weld path still depends on the missing cleat outline.",
    },
    {
        "confirmation_id": "HC-08",
        "topic": "member_b14_designation",
        "statement": "Member B14 is 150UB18.",
        "value": {"mark": "B14", "section": "150UB18"},
        "unit": None,
        "scope": "D41",
        "classification": "HUMAN_CONFIRMED_INTERPRETATION",
        "affects": ["D41-F07", "D41-F08"],
        "note": "Confirms the association previously grounded only as a candidate from the S101 callout and beam schedule.",
    },
    {
        "confirmation_id": "HC-09",
        "topic": "member_b14_name",
        "statement": "B14 STRINGER is the correct member.",
        "value": "B14 STRINGER",
        "unit": None,
        "scope": "D41",
        "classification": "HUMAN_CONFIRMED_INTERPRETATION",
        "affects": ["D41-F09"],
        "note": "Confirms the member association. The D41 drawing itself still does not print the member mark or section.",
    },
    {
        "confirmation_id": "HC-10",
        "topic": "member_b14_location",
        "statement": "The correct location is between gridlines 5 and 6, NOT C3-C5.",
        "value": {"corrected": "gridlines 5-6", "rejected": "C3-C5"},
        "unit": None,
        "scope": "D41",
        "classification": "HUMAN_CONFIRMED_INTERPRETATION",
        "affects": ["D41-F10"],
        "note": "A correction of the prior source-grounded candidate. The prior reading is preserved as SUPERSEDED_PRESERVED, not deleted. Exact setting-out, level, orientation and connection face remain unconfirmed.",
    },
    {
        "confirmation_id": "HC-11",
        "topic": "fabrication_mark",
        "statement": "The fabrication mark is 010.",
        "value": "010",
        "unit": None,
        "scope": "D41",
        "classification": "HUMAN_CONFIRMED_INTERPRETATION",
        "affects": ["D41-F11"],
        "note": "FABS 010 already represents mark 010. S402 itself prints no mark.",
    },
    {
        "confirmation_id": "HC-12",
        "topic": "quantity",
        "statement": "The quantity is 1.",
        "value": 1,
        "unit": None,
        "scope": "D41",
        "classification": "HUMAN_CONFIRMED_INTERPRETATION",
        "affects": ["D41-F12"],
        "note": "FABS 010 states '1 REQ'D AS DRN MARKED 010'. S402 itself prints no quantity.",
    },
    {
        "confirmation_id": "HC-13",
        "topic": "fwar_definition",
        "statement": "FWAR is not defined in the general structural notes.",
        "value": None,
        "unit": None,
        "scope": "D41 / S001 general notes",
        "classification": "MISSING_FABRICATION_GEOMETRY",
        "affects": ["D41-F21"],
        "note": "The S001 'STANDARD NOTES & DETAILS' page carries a 'SOME COMMON ABBREVIATIONS' list that names FILLET WELD and DOUBLE BEVEL BUTT WELD, but no FWAR definition was located in the extracted text. The definition remains unresolved.",
    },
    {
        "confirmation_id": "HC-14",
        "topic": "applicable_standards_section",
        "statement": "The drawings contain an 'Applicable standards and general fabrication notes' section.",
        "value": "section exists",
        "unit": None,
        "scope": "Drawing set documentary context",
        "classification": "HUMAN_CONFIRMED_INTERPRETATION",
        "affects": ["D41-F27"],
        "note": "Recorded as Blair's documentary observation. The exact heading was not located in the S001 OCR; the nearest located material is the S001 STANDARD NOTES & DETAILS page (GENERAL / CONCRETE / TIMBER / REINFORCEMENT / BLOCKWORK / STEELWORK plus SOME COMMON ABBREVIATIONS) and the FABS 010 GENERAL NOTES. This module does not assert that the heading was found.",
    },
    {
        "confirmation_id": "HC-15",
        "topic": "hole_sizing_convention",
        "status": "SUPERSEDED_PRESERVED",
        "superseded_by": "HC-18",
        "superseded_on": "2026-11-01",
        "superseded_reason": (
            "The user clarification supplied for M1.37 states that the general "
            "structural connection hole allowance is +4 mm, not +2 mm with a "
            "masonry-only exception. HC-15 is retained as historical evidence."
        ),
        "statement": (
            "HISTORICAL (M1.36): An M designation identifies the bolt size, not "
            "the hole diameter. Blair's normal fabrication convention allows "
            "2 mm additional diameter for holes, so M16 normally corresponds to "
            "an 18 mm hole."
        ),
        "value": {
            "normal_allowance_mm": 2,
            "example_bolt": "M16",
            "example_hole_mm": 18,
        },
        "unit": "mm",
        "scope": "HISTORICAL Blair fabrication convention (M1.36); superseded as the general rule",
        "classification": "FABRICATION_CONVENTION_OR_RULE",
        "affects": ["D41-F28"],
        "note": (
            "Preserved, not deleted. It is no longer the current general rule. "
            "It was never applied to D41."
        ),
    },
    {
        "confirmation_id": "HC-16",
        "topic": "hole_sizing_exception",
        "status": "SUPERSEDED_PRESERVED",
        "superseded_by": "HC-18",
        "superseded_on": "2026-11-01",
        "superseded_reason": (
            "The M1.37 user clarification removes the masonry-only framing: the "
            "+4 mm allowance is the general structural connection allowance, not "
            "an exception limited to masonry walls. HC-16 is retained as "
            "historical evidence."
        ),
        "statement": (
            "HISTORICAL (M1.36): The exception is bolting to a masonry wall, "
            "where the hole is 4 mm larger than the bolt diameter."
        ),
        "value": {
            "condition": "bolting to a masonry wall",
            "allowance_mm": 4,
            "example_bolt": "M16",
            "example_hole_mm": 20,
        },
        "unit": "mm",
        "scope": "HISTORICAL Blair fabrication convention exception (M1.36); superseded",
        "classification": "FABRICATION_CONVENTION_OR_RULE",
        "affects": ["D41-F28"],
        "note": (
            "Preserved, not deleted. It is no longer the current general rule. "
            "It was never applied to D41."
        ),
    },
    {
        "confirmation_id": "HC-17",
        "topic": "fabs_010_authority",
        "statement": (
            "FABS 010 represents the approved engineering design but contains "
            "fabrication decisions that were not explicitly shown on the "
            "structural drawings."
        ),
        "value": {
            "represents_approved_engineering_design": True,
            "contains_fabrication_decisions_not_explicit_on_structural_drawings": True,
        },
        "unit": None,
        "scope": "FABS 010 authority and role",
        "classification": "HUMAN_CONFIRMED_INTERPRETATION",
        "affects": ["D41-F22"],
        "note": (
            "A human-confirmed statement about authority and role. It does not "
            "make FABS 010 a signed engineering confirmation, and it does not "
            "imply that every FABS 010 detail was dimensioned on S402. Item-level "
            "classification of FABS 010 values as design representation versus "
            "fabrication decision remains unresolved."
        ),
    },
    {
        "confirmation_id": "HC-18",
        "topic": "hole_sizing_clarification",
        "status": "CURRENT",
        "supersedes": ["HC-15", "HC-16"],
        "provenance": {
            "information_source": "User clarification supplied for M1.37",
            "date": "2026-11-01",
            "channel": "M1.37 milestone brief",
            "signed_engineering_confirmation": False,
            "design_authority": False,
        },
        "statement": (
            "The latest user clarification states that Blair's general "
            "structural connection hole allowance is 4 mm, not 2 mm with a "
            "masonry-only exception. The +4 mm allowance is not automatically "
            "applied to every project or connection: hole type, governing "
            "specifications and engineering requirements must be checked."
        ),
        "value": {
            "general_allowance_mm": 4,
            "example_bolt": "M16",
            "example_hole_mm": 20,
        },
        "unit": "mm",
        "scope": (
            "General structural connection holes. Project/connection-specific "
            "application requires checking hole type, governing specifications "
            "and engineering requirements."
        ),
        "classification": "FABRICATION_CONVENTION_OR_RULE",
        "affects": ["D41-F16", "D41-F17", "D41-F28"],
        "note": (
            "The current general rule. It is not a universal engineering standard, "
            "it does not resolve a D41 hole diameter, and it is not applied to D41. "
            "The historical HC-15/HC-16 statement remains preserved as superseded."
        ),
    },
)

# ---------------------------------------------------------------------------
# Hole-sizing rule record
# ---------------------------------------------------------------------------
HOLE_SIZING_RULE = {
    "rule_id": "FAB-CONV-01",
    "status": "CURRENT",
    "statement": "An M designation identifies the bolt size, not the hole diameter.",
    "current_rule": {
        "confirmation_id": "HC-18",
        "information_source": "User clarification supplied for M1.37",
        "date": "2026-11-01",
        "allowance_mm": 4,
        "meaning": "hole diameter = bolt designation + 4 mm",
        "example": {"bolt": "M16", "hole_mm": 20},
        "scope": (
            "General structural connection holes. Not automatically applied to "
            "every project or connection."
        ),
        "application_conditions": [
            "Check the hole type.",
            "Check the governing specifications.",
            "Check the engineering requirements.",
        ],
        "is_engineering_standard": False,
        "is_universal_rule": False,
    },
    "historical_rule": {
        "status": "SUPERSEDED_PRESERVED",
        "confirmation_ids": ["HC-15", "HC-16"],
        "information_source": "Blair (recorded in M1.36)",
        "date": "2026-11-01",
        "normal_allowance_mm": 2,
        "normal_example": {"bolt": "M16", "hole_mm": 18},
        "masonry_exception_mm": 4,
        "masonry_example": {"bolt": "M16", "hole_mm": 20},
        "superseded_by": "HC-18",
        "superseded_on": "2026-11-01",
        "superseded_reason": (
            "The latest user clarification states a general +4 mm structural "
            "connection allowance rather than a +2 mm normal rule with a "
            "masonry-only exception."
        ),
    },
    "scope": (
        "A fabrication convention. It is not an engineering standard, not a "
        "universal rule and not a D41 design value."
    ),
    "is_engineering_standard": False,
    "is_universal_rule": False,
    "applied_to_d41": False,
    "d41_project_hole_diameter": None,
    "d41_status": "UNRESOLVED",
    "observations": [
        "The current clarification states a general +4 mm allowance for structural connection holes (M16 -> 20 mm arithmetic example).",
        "FABS 010 rev 2 states 'ALL HOLES 20 mm DIAM UNO'. That is M16 + 4 mm and is arithmetically consistent with the current clarification, but consistency is not an application.",
        "The former +2 mm normal / masonry-only exception is preserved as historical and superseded; it is no longer the current general rule.",
        "The current rule is not applied to D41. The D41 hole type, governing specification and engineering requirement remain unresolved.",
        "FABS 010 does not separate the four chemset holes from the two bolt holes; one 'all holes' note may conflate different hole types.",
    ],
    "open_questions": [
        "Does the general +4 mm allowance apply to both the 4 x M16 chemset holes and the 2 x M16 8.8/S bolt holes on D41?",
        "What hole type and governing specification apply to each D41 hole group?",
        "What design hole diameter does the engineer require for each hole group?",
        "Is any connection-specific exception required despite the general allowance?",
    ],
}

# ---------------------------------------------------------------------------
# M1.37 correction of the M1.36 hole rule
# ---------------------------------------------------------------------------
#: Every place the prior +2 mm normal / masonry-only +4 mm statement was
#: recorded in M1.36. The list is the correction register's own audit trail: it
#: names the records that were updated, not source evidence that was deleted.
M136_PREVIOUS_RULE_LOCATIONS = (
    "HC-15 (M1.36 hole_sizing_convention)",
    "HC-16 (M1.36 hole_sizing_exception)",
    "HOLE_SIZING_RULE.normal_convention",
    "HOLE_SIZING_RULE.exception",
    "D41-F16 note",
    "D41-F17 note",
    "D41-F28 value (copied rule)",
    "GAP-D41-CHEMSET-HOLE-DIAMETER.why_missing",
    "GAP-D41-BOLT-HOLE-DIAMETER.why_missing",
    "DEC-02 question",
    "READINESS.confirmed_this_milestone",
    "READINESS.seven_item_status.hole_diameter_and_spec",
    "KNOWLEDGE_STATUS.recorded_convention_not_project_value",
    "KNOWLEDGE_STATUS.inferred_explicitly_not_adopted",
    "DOCUMENTARY_OBSERVATIONS DOC-OBS-03",
    "M1.36 report and /tmp/m1_36 outputs (left untouched as historical artefacts)",
)

M136_CORRECTION = {
    "correction_id": "M1.37-HOLE-RULE-CORRECTION-01",
    "milestone": "M1.37",
    "date": "2026-11-01",
    "subject": "Hole-sizing rule",
    "previous_statement": (
        "Blair's normal fabrication convention allows +2 mm (M16 -> 18 mm), "
        "with a +4 mm exception only when bolting to a masonry wall."
    ),
    "previous_status": "SUPERSEDED_PRESERVED",
    "current_statement": (
        "The latest user clarification states that Blair's general structural "
        "connection hole allowance is +4 mm. It is not automatically applied to "
        "every project or connection; hole type, governing specifications and "
        "engineering requirements must be checked."
    ),
    "current_status": "CURRENT",
    "current_confirmation_id": "HC-18",
    "historical_confirmation_ids": ["HC-15", "HC-16"],
    "previous_locations": list(M136_PREVIOUS_RULE_LOCATIONS),
    "historical_statement_preserved": True,
    "historical_statement_deleted": False,
    "d41_gate_changed": False,
    "d41_gate": "REFUSED",
    "d41_hole_diameter_resolved": False,
    "application_rule": (
        "Do not apply +4 mm automatically. Check hole type, governing "
        "specifications and engineering requirements first."
    ),
}

# ---------------------------------------------------------------------------
# Evidence register
# ---------------------------------------------------------------------------
# Each fact carries the three source layers separately:
#   s402          - what the design drawing prints / what is derived from it
#   fabs_010      - what FABS 010 represents (never promoted by this module)
#   human         - confirmation ids from the register above
# ``resolution`` is the strongest supported status across those layers.
FACTS = (
    {
        "fact_id": "D41-F01",
        "property": "plate_outline",
        "value": {"width_mm": 350, "height_mm": 250},
        "unit": "mm",
        "resolution": "DERIVED_AND_HUMAN_CONFIRMED",
        "classification": "STRUCTURAL_DRAWING_SPECIFICATION",
        "s402": {
            "status": "DERIVED",
            "text": "Explicit dimension chain 170 / 150 / 30 horizontal and 40 / 170 / 40 vertical; 170+150+30 = 350 and 40+170+40 = 250.",
            "explicit_value": None,
            "derived_value": {"width_mm": 350, "height_mm": 250},
        },
        "fabs_010": {
            "role": "CONSISTENT_WITH_S402_DESIGN_REPRESENTATION",
            "text": "250X10FL x 350 LENGTH",
        },
        "human": ["HC-01"],
        "blocking": False,
        "note": "The outline is calculated from S402's own printed dimensions, not measured from the raster. Blair confirms 350 x 250 x 10 mm.",
    },
    {
        "fact_id": "D41-F02",
        "property": "plate_thickness",
        "value": 10,
        "unit": "mm",
        "resolution": "CONFIRMED_DIRECT_AND_HUMAN",
        "classification": "STRUCTURAL_DRAWING_SPECIFICATION",
        "s402": {"status": "EXPLICIT", "text": "10mm PL", "explicit_value": "10mm"},
        "fabs_010": {
            "role": "CONSISTENT_WITH_S402_DESIGN_REPRESENTATION",
            "text": "250X10FL (10 mm flat plate)",
        },
        "human": ["HC-01"],
        "blocking": False,
        "note": "Direct design text and human confirmation agree.",
    },
    {
        "fact_id": "D41-F03",
        "property": "plate_hole_centres",
        "value": [
            {"hole_id": "D41-H1", "x": 170, "y": 40},
            {"hole_id": "D41-H2", "x": 320, "y": 40},
            {"hole_id": "D41-H3", "x": 170, "y": 210},
            {"hole_id": "D41-H4", "x": 320, "y": 210},
        ],
        "unit": "mm",
        "resolution": "DERIVED",
        "classification": "STRUCTURAL_DRAWING_SPECIFICATION",
        "s402": {
            "status": "DERIVED",
            "text": "Four hole circles and the dimension chain fix the centres; no centre is separately dimensioned as an absolute coordinate.",
            "explicit_value": None,
            "derived_value": "four centres from the 170/150/30 and 40/170/40 chains",
        },
        "fabs_010": {
            "role": "CONSISTENT_WITH_S402_DESIGN_REPRESENTATION",
            "text": "170 / 150 / 30 and 40 / 170 / 40 shown on sheet 010",
        },
        "human": ["HC-01"],
        "blocking": False,
        "note": "Blair confirms the plate envelope, not each centre independently. The derivation is retained as DERIVED.",
    },
    {
        "fact_id": "D41-F04",
        "property": "bolt_designation",
        "value": {"chemsets": "4 x M16", "bolts": "2 x M16 8.8/S"},
        "unit": None,
        "resolution": "CONFIRMED_DIRECT_AND_HUMAN",
        "classification": "STRUCTURAL_DRAWING_SPECIFICATION",
        "s402": {
            "status": "EXPLICIT",
            "text": "4 - M16 CHEMSETS; 10mm WEB CLEAT + 2 - M16 8.8/S BOLTS",
            "explicit_value": "M16",
        },
        "fabs_010": {
            "role": "NOT_PRESENT",
            "text": "No M16 designation is printed in the sheet 010 text layer; the general note says ALL HOLES 20 mm DIAM UNO.",
        },
        "human": ["HC-02"],
        "blocking": False,
        "note": "The M16 designation is a bolt/anchor size, not a hole diameter (HC-18).",
    },
    {
        "fact_id": "D41-F05",
        "property": "cleat_thickness",
        "value": 10,
        "unit": "mm",
        "resolution": "CONFIRMED_DIRECT_AND_HUMAN",
        "classification": "STRUCTURAL_DRAWING_SPECIFICATION",
        "s402": {
            "status": "EXPLICIT",
            "text": "10mm WEB CLEAT",
            "explicit_value": "10mm",
        },
        "fabs_010": {
            "role": "CONSISTENT_WITH_S402_DESIGN_REPRESENTATION",
            "text": "PL023 80X10PL (10 mm plate)",
        },
        "human": ["HC-03"],
        "blocking": False,
        "note": "The design text fixes the cleat thickness even though the outline is not dimensioned.",
    },
    {
        "fact_id": "D41-F06",
        "property": "weld_specification",
        "value": "6 mm continuous fillet, all around the cleat/plate interface",
        "unit": "mm",
        "resolution": "CONFIRMED_DIRECT_AND_HUMAN",
        "classification": "STRUCTURAL_DRAWING_SPECIFICATION",
        "s402": {
            "status": "EXPLICIT",
            "text": "Size-6 fillet weld symbol with an all-around circle; S001 STEELWORK note 4 requires 6 mm continuous fillet welds unless noted otherwise.",
            "explicit_value": "6mm",
        },
        "fabs_010": {
            "role": "CONSISTENT_WITH_S402_DESIGN_REPRESENTATION",
            "text": "ALL WELDS 6 mm CONT. F.W (SP E48XX)UNO",
        },
        "human": ["HC-07"],
        "blocking": False,
        "note": "The specification is confirmed; the weld path/length is not (D41-F23).",
    },
    {
        "fact_id": "D41-F07",
        "property": "member_mark",
        "value": "B14",
        "unit": None,
        "resolution": "CONFIRMED_BY_HUMAN",
        "classification": "HUMAN_CONFIRMED_INTERPRETATION",
        "s402": {
            "status": "ABSENT",
            "text": "Detail 41 carries no member mark; the detail bubble references S101.",
            "explicit_value": None,
        },
        "fabs_010": {"role": "NOT_PRESENT", "text": "No B14 callout on sheet 010."},
        "human": ["HC-08", "HC-09"],
        "blocking": False,
        "note": "Confirmed by Blair. The design drawing itself does not print it.",
    },
    {
        "fact_id": "D41-F08",
        "property": "member_section",
        "value": "150UB18",
        "unit": None,
        "resolution": "CONFIRMED_BY_HUMAN",
        "classification": "HUMAN_CONFIRMED_INTERPRETATION",
        "s402": {
            "status": "ABSENT_IN_D41_SCHEDULE_CANDIDATE",
            "text": "S101 beam schedule gives B14 = 150UB18; D41 itself does not print the section.",
            "explicit_value": None,
        },
        "fabs_010": {"role": "NOT_PRESENT", "text": "No B14/150UB18 callout on sheet 010."},
        "human": ["HC-08"],
        "blocking": False,
        "note": "Human confirmation converts the S101 candidate into a confirmed association, but does not add the section to D41's own text.",
    },
    {
        "fact_id": "D41-F09",
        "property": "member_name",
        "value": "B14 STRINGER",
        "unit": None,
        "resolution": "CONFIRMED_BY_HUMAN",
        "classification": "HUMAN_CONFIRMED_INTERPRETATION",
        "s402": {
            "status": "ABSENT_IN_D41_S101_CANDIDATE",
            "text": "S101 callout 41/S402 points to B14 (STRINGER); D41 itself prints no member name.",
            "explicit_value": None,
        },
        "fabs_010": {"role": "NOT_PRESENT", "text": "No STRINGER callout on sheet 010."},
        "human": ["HC-09"],
        "blocking": False,
        "note": "Confirms the association recorded as a candidate in M1.32/M1.33.",
    },
    {
        "fact_id": "D41-F10",
        "property": "member_location",
        "value": "gridlines 5-6",
        "unit": None,
        "resolution": "HUMAN_CORRECTED",
        "classification": "HUMAN_CONFIRMED_INTERPRETATION",
        "s402": {
            "status": "PRIOR_CANDIDATE_SUPERSEDED",
            "text": "M1.32/M1.33 recorded the S101 callout as the B14 (STRINGER) line near grid C3-C5.",
            "explicit_value": None,
        },
        "fabs_010": {"role": "NOT_PRESENT", "text": "No plan location on sheet 010."},
        "human": ["HC-10"],
        "blocking": False,
        "note": "Corrected to gridlines 5-6. The prior C3-C5 reading is preserved in b14_correction prior_value.",
    },
    {
        "fact_id": "D41-F11",
        "property": "fabrication_mark",
        "value": "010",
        "unit": None,
        "resolution": "CONFIRMED_BY_HUMAN",
        "classification": "HUMAN_CONFIRMED_INTERPRETATION",
        "s402": {
            "status": "ABSENT",
            "text": "Detail 41 has no fabrication mark; S402 carries no material list.",
            "explicit_value": None,
        },
        "fabs_010": {
            "role": "FABRICATION_BOOKKEEPING_HUMAN_CONFIRMED",
            "text": "1 REQ'D AS DRN MARKED 010",
        },
        "human": ["HC-11"],
        "blocking": False,
        "note": "Human-confirmed fabrication bookkeeping value. It is not promoted to S402 text.",
    },
    {
        "fact_id": "D41-F12",
        "property": "quantity",
        "value": 1,
        "unit": None,
        "resolution": "CONFIRMED_BY_HUMAN",
        "classification": "HUMAN_CONFIRMED_INTERPRETATION",
        "s402": {
            "status": "ABSENT",
            "text": "Detail 41 has no quantity; S402 carries no material list.",
            "explicit_value": None,
        },
        "fabs_010": {
            "role": "FABRICATION_BOOKKEEPING_HUMAN_CONFIRMED",
            "text": "QTY 1; 1 REQ'D AS DRN",
        },
        "human": ["HC-12"],
        "blocking": False,
        "note": "Human-confirmed fabrication bookkeeping value.",
    },
    {
        "fact_id": "D41-F13",
        "property": "cleat_outline",
        "value": None,
        "unit": None,
        "resolution": "MISSING",
        "classification": "MISSING_FABRICATION_GEOMETRY",
        "s402": {
            "status": "ABSENT",
            "text": "10mm WEB CLEAT text only; no width, height/length, shape or position is dimensioned.",
            "explicit_value": None,
        },
        "fabs_010": {
            "role": "REPRESENTED_IN_FABS_010_NOT_EXPLICIT_ON_S402_UNCLASSIFIED",
            "text": "PL023 80X10PL, length 120, qty 1; section A-A 60/48/50",
        },
        "human": ["HC-04"],
        "blocking": True,
        "note": "Blair confirms the outline dimensions are not shown. FABS 010's PL023 value is not adopted; it is not classified as design representation or fabrication decision.",
    },
    {
        "fact_id": "D41-F14",
        "property": "cleat_hole_positions",
        "value": None,
        "unit": None,
        "resolution": "MISSING",
        "classification": "MISSING_FABRICATION_GEOMETRY",
        "s402": {
            "status": "ABSENT",
            "text": "Two M16 bolt symbols are shown in the cleat; no positions or edge distances are dimensioned.",
            "explicit_value": None,
        },
        "fabs_010": {
            "role": "REPRESENTED_IN_FABS_010_NOT_EXPLICIT_ON_S402_UNCLASSIFIED",
            "text": "Section A-A 60/48/50",
        },
        "human": ["HC-05"],
        "blocking": True,
        "note": "Blair confirms the cleat hole positions are not shown. FABS 010 section A-A is not adopted.",
    },
    {
        "fact_id": "D41-F15",
        "property": "bolt_positions_and_allocation",
        "value": None,
        "unit": None,
        "resolution": "MISSING",
        "classification": "MISSING_FABRICATION_GEOMETRY",
        "s402": {
            "status": "ABSENT",
            "text": "2 - M16 8.8/S BOLTS are designated; no positions, edge distances or allocation are dimensioned.",
            "explicit_value": None,
        },
        "fabs_010": {
            "role": "REPRESENTED_IN_FABS_010_NOT_EXPLICIT_ON_S402_UNCLASSIFIED",
            "text": "Section A-A 60/48/50",
        },
        "human": ["HC-06"],
        "blocking": True,
        "note": "Blair confirms the bolt positions are not shown. No allocation is inferred.",
    },
    {
        "fact_id": "D41-F16",
        "property": "chemset_hole_diameter",
        "value": None,
        "unit": "mm",
        "resolution": "UNRESOLVED",
        "classification": "MISSING_FABRICATION_GEOMETRY",
        "s402": {
            "status": "ABSENT",
            "text": "Four M16 chemset circles are drawn with no diameter text.",
            "explicit_value": None,
        },
        "fabs_010": {
            "role": "FABRICATION_CONVENTION_OR_PRACTICE",
            "text": "ALL HOLES 20 mm DIAM UNO",
        },
        "human": ["HC-18"],
        "blocking": True,
        "note": (
            "The M16 designation and the current general +4 mm allowance do not "
            "fix a project hole diameter. 20 mm is the arithmetic example, not a "
            "D41 value. The historical +2 mm/M16 -> 18 mm statement is preserved "
            "as superseded and is not current."
        ),
    },
    {
        "fact_id": "D41-F17",
        "property": "bolt_hole_diameter",
        "value": None,
        "unit": "mm",
        "resolution": "UNRESOLVED",
        "classification": "MISSING_FABRICATION_GEOMETRY",
        "s402": {
            "status": "ABSENT",
            "text": "Two M16 8.8/S bolt circles are drawn with no diameter text.",
            "explicit_value": None,
        },
        "fabs_010": {
            "role": "FABRICATION_CONVENTION_OR_PRACTICE",
            "text": "ALL HOLES 20 mm DIAM UNO",
        },
        "human": ["HC-18"],
        "blocking": True,
        "note": (
            "The current general +4 mm allowance would give M16 -> 20 mm as an "
            "arithmetic example, but this is a convention, not a confirmed D41 "
            "design value. Hole type, governing specification and engineering "
            "requirement are unchecked, so it is not applied."
        ),
    },
    {
        "fact_id": "D41-F18",
        "property": "hole_type_and_anchor_specification",
        "value": None,
        "unit": None,
        "resolution": "UNRESOLVED",
        "classification": "MISSING_FABRICATION_GEOMETRY",
        "s402": {
            "status": "PARTIAL",
            "text": "4 - M16 CHEMSETS designates the anchor type; no drill depth, anchor grade or hole type is stated.",
            "explicit_value": "M16 chemset designation only",
        },
        "fabs_010": {"role": "NOT_PRESENT", "text": "No chemset specification on sheet 010."},
        "human": [],
        "blocking": True,
        "note": "The chemset designation is not the complete anchor specification.",
    },
    {
        "fact_id": "D41-F19",
        "property": "steel_grade",
        "value": None,
        "unit": None,
        "resolution": "UNRESOLVED",
        "classification": "MISSING_FABRICATION_GEOMETRY",
        "s402": {
            "status": "ABSENT",
            "text": "S001 STEELWORK note 1 requires NZS 3404 and AS 1554.1 but states no grade; S402 Detail 41 states no grade.",
            "explicit_value": None,
        },
        "fabs_010": {
            "role": "REPRESENTED_IN_FABS_010_NOT_EXPLICIT_ON_S402_UNCLASSIFIED",
            "text": "STEEL GRADE 300+",
        },
        "human": [],
        "blocking": True,
        "note": "Blair supplied no steel grade. FABS 010's 300+ remains a represented value with unresolved item-level authority; it is not adopted.",
    },
    {
        "fact_id": "D41-F20",
        "property": "drawing_units",
        "value": None,
        "unit": None,
        "resolution": "UNRESOLVED",
        "classification": "ENGINEERING_OR_DRAFTING_DECISION_REQUIRED",
        "s402": {
            "status": "ABSENT",
            "text": "Bare numbers 170 / 150 / 30 / 40 / 170 / 40; '10mm PL', '6mm' weld and '25mm' dry pack give local mm context but no 'all dimensions in mm' assertion.",
            "explicit_value": None,
        },
        "fabs_010": {
            "role": "CONSISTENT_WITH_S402_DESIGN_REPRESENTATION",
            "text": "Sheet 010 dimensions are millimetres (350, 250, 120, 20).",
        },
        "human": [],
        "blocking": True,
        "note": "Blair's values are given in millimetres, but no human statement asserts the design drawing's unit convention. Unit ambiguity still blocks dimensional fabrication output.",
    },
    {
        "fact_id": "D41-F21",
        "property": "fwar_definition",
        "value": None,
        "unit": None,
        "resolution": "UNRESOLVED",
        "classification": "MISSING_FABRICATION_GEOMETRY",
        "s402": {
            "status": "ABSENT_DEFINITION",
            "text": "FWAR is used in weld call-outs elsewhere in the set (for example S401/S402 details) but no definition was located in S001's GENERAL/STEELWORK notes or its SOME COMMON ABBREVIATIONS list.",
            "explicit_value": None,
        },
        "fabs_010": {
            "role": "NOT_PRESENT",
            "text": "Sheet 010 writes 'F.W', not 'FWAR'; the FABS general note does not define FWAR either.",
        },
        "human": ["HC-13"],
        "blocking": False,
        "note": "Blair confirms FWAR is not defined in the general structural notes. The meaning remains unresolved for this milestone. The codebase's prior FWAR = fillet weld all round reading is a separate human review decision and is not re-asserted as D41 confirmation.",
    },
    {
        "fact_id": "D41-F22",
        "property": "fabs_010_authority",
        "value": {
            "represents_approved_engineering_design": True,
            "contains_fabrication_decisions_not_explicit_on_structural_drawings": True,
        },
        "unit": None,
        "resolution": "CONFIRMED_BY_HUMAN",
        "classification": "APPROVED_FABRICATION_DRAWING_INFORMATION",
        "s402": {
            "status": "NOT_APPLICABLE",
            "text": "S402 does not describe FABS 010's authority.",
            "explicit_value": None,
        },
        "fabs_010": {
            "role": "NOT_APPLICABLE",
            "text": "Sheet 010 rev 2, issued for fabrication 30/04/18, contract 1129, WMF Draughting / Fabrication Solutions Ltd.",
        },
        "human": ["HC-17"],
        "blocking": False,
        "note": "Records Blair's authority statement while preserving the two distinctions: S402-explicit content, FABS-represented content, and fabrication decisions introduced in FABS 010 are not collapsed.",
    },
    {
        "fact_id": "D41-F23",
        "property": "weld_path_and_length",
        "value": None,
        "unit": None,
        "resolution": "MISSING",
        "classification": "MISSING_FABRICATION_GEOMETRY",
        "s402": {
            "status": "DERIVED_REQUIRES_CLEAT",
            "text": "The all-around symbol fixes the weld type and size; the path length depends on the undimensioned cleat outline.",
            "explicit_value": None,
        },
        "fabs_010": {
            "role": "REPRESENTED_IN_FABS_010_NOT_EXPLICIT_ON_S402_UNCLASSIFIED",
            "text": "ALL WELDS 6 mm CONT. F.W UNO",
        },
        "human": ["HC-07"],
        "blocking": True,
        "note": "No weld path is drawn or dimensioned. Do not infer a length from the raster.",
    },
    {
        "fact_id": "D41-F24",
        "property": "member_orientation_and_setting_out",
        "value": None,
        "unit": None,
        "resolution": "UNRESOLVED",
        "classification": "MISSING_FABRICATION_GEOMETRY",
        "s402": {
            "status": "ABSENT",
            "text": "D41's member section is not dimensioned; the detail does not state level, orientation, connection face or setting-out.",
            "explicit_value": None,
        },
        "fabs_010": {"role": "NOT_PRESENT", "text": "No member setting-out on sheet 010."},
        "human": ["HC-10"],
        "blocking": True,
        "note": "The location is corrected to gridlines 5-6, but exact setting-out, level, orientation and connection face remain unconfirmed.",
    },
    {
        "fact_id": "D41-F25",
        "property": "engineering_approval",
        "value": False,
        "unit": None,
        "resolution": "REQUIRED_APPROVAL",
        "classification": "ENGINEERING_OR_DRAFTING_DECISION_REQUIRED",
        "s402": {
            "status": "NOT_APPLICABLE",
            "text": "No engineering approval of a fabrication drawing is recorded.",
            "explicit_value": None,
        },
        "fabs_010": {
            "role": "NOT_APPLICABLE",
            "text": "Issued for fabrication by the fabricator; not a SteelSpec engineering approval.",
        },
        "human": [],
        "blocking": True,
        "note": "Human confirmations are not engineering approval.",
    },
    {
        "fact_id": "D41-F26",
        "property": "fabrication_readiness",
        "value": False,
        "unit": None,
        "resolution": "REQUIRED_APPROVAL",
        "classification": "ENGINEERING_OR_DRAFTING_DECISION_REQUIRED",
        "s402": {
            "status": "NOT_APPLICABLE",
            "text": "The design set does not establish fabrication readiness.",
            "explicit_value": None,
        },
        "fabs_010": {
            "role": "NOT_APPLICABLE",
            "text": "A fabricator shop drawing is not SteelSpec fabrication release evidence.",
        },
        "human": [],
        "blocking": True,
        "note": "Missing geometry and missing approval both block fabrication readiness.",
    },
    {
        "fact_id": "D41-F27",
        "property": "documentary_context",
        "value": "Applicable standards and general fabrication notes section reported by Blair",
        "unit": None,
        "resolution": "CONFIRMED_BY_HUMAN",
        "classification": "HUMAN_CONFIRMED_INTERPRETATION",
        "s402": {
            "status": "PARTIALLY_LOCATED",
            "text": "S001 p2 'STANDARD NOTES & DETAILS' carries GENERAL / CONCRETE / TIMBER / REINFORCEMENT / BLOCKWORK / STEELWORK notes and a 'SOME COMMON ABBREVIATIONS' list. No exact heading 'Applicable standards and general fabrication notes' was located in the extracted text.",
            "explicit_value": None,
        },
        "fabs_010": {
            "role": "CONSISTENT_WITH_S402_DESIGN_REPRESENTATION",
            "text": "Sheet 010 carries a GENERAL NOTES block (ALL HOLES, ALL WELDS, STEEL GRADE).",
        },
        "human": ["HC-14"],
        "blocking": False,
        "note": "Recorded as Blair's documentary observation with the locating caveat. It does not become a claim that the exact heading was found.",
    },
    {
        "fact_id": "D41-F28",
        "property": "hole_sizing_convention",
        "value": copy.deepcopy(HOLE_SIZING_RULE),
        "unit": "mm",
        "resolution": "CONFIRMED_BY_HUMAN",
        "classification": "FABRICATION_CONVENTION_OR_RULE",
        "s402": {
            "status": "NOT_APPLICABLE",
            "text": "S402 states no hole diameter and no fabrication convention.",
            "explicit_value": None,
        },
        "fabs_010": {
            "role": "FABRICATION_CONVENTION_OR_PRACTICE",
            "text": "ALL HOLES 20 mm DIAM UNO",
        },
        "human": ["HC-18"],
        "blocking": False,
        "note": (
            "Current general convention only. The historical +2 mm/masonry "
            "statement is preserved inside the value as superseded. It is not a "
            "project value and is not applied to D41."
        ),
    },
)

# ---------------------------------------------------------------------------
# B14 correction
# ---------------------------------------------------------------------------
B14_CORRECTION = {
    "subject": "D41 member association and plan location",
    "prior": {
        "mark": "B14",
        "name": "B14 (STRINGER)",
        "section": "150UB18",
        "location": "C3-C5",
        "status": "CANDIDATE_SOURCE_GROUNDED",
        "source": "M1.32 d41_geometry_reassessment / M1.33 seven-item comparison (S101 callout 41/S402)",
        "preserved": True,
        "preserved_status": "SUPERSEDED_PRESERVED",
    },
    "corrected": {
        "mark": "B14",
        "name": "B14 STRINGER",
        "section": "150UB18",
        "location": "gridlines 5-6",
        "status": "HUMAN_CORRECTED_CONFIRMED",
        "source": "Blair, HC-08 / HC-09 / HC-10, 2026-11-01",
    },
    "correction": "The location is corrected from C3-C5 to gridlines 5-6. The member is confirmed as B14 STRINGER, 150UB18.",
    "preservation_rule": "The prior C3-C5 reading is retained above as SUPERSEDED_PRESERVED. It is not deleted and it is not presented as current.",
    "residual_unknowns": [
        "Exact setting-out dimensions and level for the connection.",
        "Member orientation and which face receives the cleat/plate.",
        "Number of occurrences.",
    ],
}

# ---------------------------------------------------------------------------
# S402 vs FABS 010 comparison
# ---------------------------------------------------------------------------
S402_VS_FABS_010 = (
    {
        "row_id": "CMP-01",
        "property": "Plate outline",
        "fact_id": "D41-F01",
        "s402_status": "DERIVED",
        "s402_text": "170+150+30 = 350; 40+170+40 = 250",
        "fabs_010_text": "250X10FL x 350 LENGTH",
        "fabs_010_role": "CONSISTENT_WITH_S402_DESIGN_REPRESENTATION",
        "human_confirmation": ["HC-01"],
        "classification": "DERIVED_FROM_S402_AND_HUMAN_CONFIRMED",
        "explicit_on_s402": False,
        "promotion_allowed": False,
    },
    {
        "row_id": "CMP-02",
        "property": "Plate thickness",
        "fact_id": "D41-F02",
        "s402_status": "EXPLICIT",
        "s402_text": "10mm PL",
        "fabs_010_text": "250X10FL",
        "fabs_010_role": "CONSISTENT_WITH_S402_DESIGN_REPRESENTATION",
        "human_confirmation": ["HC-01"],
        "classification": "EXPLICIT_ON_S402",
        "explicit_on_s402": True,
        "promotion_allowed": False,
    },
    {
        "row_id": "CMP-03",
        "property": "Steel grade",
        "fact_id": "D41-F19",
        "s402_status": "ABSENT",
        "s402_text": "No grade stated in S001 STEELWORK notes or S402 Detail 41",
        "fabs_010_text": "STEEL GRADE 300+",
        "fabs_010_role": "REPRESENTED_IN_FABS_010_NOT_EXPLICIT_ON_S402_UNCLASSIFIED",
        "human_confirmation": [],
        "classification": "REPRESENTED_IN_FABS_010_NOT_EXPLICIT_ON_S402",
        "explicit_on_s402": False,
        "promotion_allowed": False,
    },
    {
        "row_id": "CMP-04",
        "property": "Four chemset hole centres",
        "fact_id": "D41-F03",
        "s402_status": "DERIVED",
        "s402_text": "Four circles fixed by the explicit dimension chains",
        "fabs_010_text": "170 / 150 / 30 and 40 / 170 / 40 on sheet 010",
        "fabs_010_role": "CONSISTENT_WITH_S402_DESIGN_REPRESENTATION",
        "human_confirmation": ["HC-01"],
        "classification": "DERIVED_FROM_S402",
        "explicit_on_s402": False,
        "promotion_allowed": False,
    },
    {
        "row_id": "CMP-05",
        "property": "Bolt designation",
        "fact_id": "D41-F04",
        "s402_status": "EXPLICIT",
        "s402_text": "4 - M16 CHEMSETS; 2 - M16 8.8/S BOLTS",
        "fabs_010_text": "No M16 designation printed; ALL HOLES 20 mm DIAM UNO",
        "fabs_010_role": "NOT_PRESENT",
        "human_confirmation": ["HC-02"],
        "classification": "EXPLICIT_ON_S402",
        "explicit_on_s402": True,
        "promotion_allowed": False,
    },
    {
        "row_id": "CMP-06",
        "property": "Cleat outline and dimensions",
        "fact_id": "D41-F13",
        "s402_status": "ABSENT",
        "s402_text": "10mm WEB CLEAT text only; no outline dimensioned",
        "fabs_010_text": "PL023 80X10PL, length 120",
        "fabs_010_role": "REPRESENTED_IN_FABS_010_NOT_EXPLICIT_ON_S402_UNCLASSIFIED",
        "human_confirmation": ["HC-04"],
        "classification": "REPRESENTED_IN_FABS_010_NOT_EXPLICIT_ON_S402",
        "explicit_on_s402": False,
        "promotion_allowed": False,
    },
    {
        "row_id": "CMP-07",
        "property": "Cleat thickness",
        "fact_id": "D41-F05",
        "s402_status": "EXPLICIT",
        "s402_text": "10mm WEB CLEAT",
        "fabs_010_text": "PL023 80X10PL",
        "fabs_010_role": "CONSISTENT_WITH_S402_DESIGN_REPRESENTATION",
        "human_confirmation": ["HC-03"],
        "classification": "EXPLICIT_ON_S402",
        "explicit_on_s402": True,
        "promotion_allowed": False,
    },
    {
        "row_id": "CMP-08",
        "property": "Cleat hole positions",
        "fact_id": "D41-F14",
        "s402_status": "ABSENT",
        "s402_text": "Two M16 symbols shown; no positions dimensioned",
        "fabs_010_text": "Section A-A 60/48/50",
        "fabs_010_role": "REPRESENTED_IN_FABS_010_NOT_EXPLICIT_ON_S402_UNCLASSIFIED",
        "human_confirmation": ["HC-05"],
        "classification": "REPRESENTED_IN_FABS_010_NOT_EXPLICIT_ON_S402",
        "explicit_on_s402": False,
        "promotion_allowed": False,
    },
    {
        "row_id": "CMP-09",
        "property": "Bolt positions and allocation",
        "fact_id": "D41-F15",
        "s402_status": "ABSENT",
        "s402_text": "2 - M16 8.8/S BOLTS designated; no positions or allocation",
        "fabs_010_text": "Section A-A 60/48/50",
        "fabs_010_role": "REPRESENTED_IN_FABS_010_NOT_EXPLICIT_ON_S402_UNCLASSIFIED",
        "human_confirmation": ["HC-06"],
        "classification": "REPRESENTED_IN_FABS_010_NOT_EXPLICIT_ON_S402",
        "explicit_on_s402": False,
        "promotion_allowed": False,
    },
    {
        "row_id": "CMP-10",
        "property": "Hole diameter (chemset and bolt)",
        "fact_id": "D41-F16",
        "s402_status": "ABSENT",
        "s402_text": "Circles drawn; no diameter",
        "fabs_010_text": "ALL HOLES 20 mm DIAM UNO",
        "fabs_010_role": "FABRICATION_CONVENTION_OR_PRACTICE",
        "human_confirmation": ["HC-18"],
        "classification": "CONVENTION_RECORDED_DESIGN_VALUE_UNRESOLVED",
        "explicit_on_s402": False,
        "promotion_allowed": False,
    },
    {
        "row_id": "CMP-11",
        "property": "Weld specification",
        "fact_id": "D41-F06",
        "s402_status": "EXPLICIT",
        "s402_text": "Size-6 fillet, all-around symbol; S001 note 4",
        "fabs_010_text": "ALL WELDS 6 mm CONT. F.W (SP E48XX)UNO",
        "fabs_010_role": "CONSISTENT_WITH_S402_DESIGN_REPRESENTATION",
        "human_confirmation": ["HC-07"],
        "classification": "EXPLICIT_ON_S402",
        "explicit_on_s402": True,
        "promotion_allowed": False,
    },
    {
        "row_id": "CMP-12",
        "property": "Weld path and length",
        "fact_id": "D41-F23",
        "s402_status": "DERIVED_REQUIRES_CLEAT",
        "s402_text": "All-around symbol; no path dimensioned",
        "fabs_010_text": "No path dimension printed",
        "fabs_010_role": "NOT_PRESENT",
        "human_confirmation": ["HC-07"],
        "classification": "MISSING_GEOMETRY",
        "explicit_on_s402": False,
        "promotion_allowed": False,
    },
    {
        "row_id": "CMP-13",
        "property": "Member mark and section",
        "fact_id": "D41-F07",
        "s402_status": "ABSENT_IN_D41_S101_CANDIDATE",
        "s402_text": "D41 prints no member mark; S101 schedule B14 = 150UB18",
        "fabs_010_text": "No B14 callout",
        "fabs_010_role": "NOT_PRESENT",
        "human_confirmation": ["HC-08", "HC-09"],
        "classification": "HUMAN_CONFIRMED",
        "explicit_on_s402": False,
        "promotion_allowed": False,
    },
    {
        "row_id": "CMP-14",
        "property": "Member location",
        "fact_id": "D41-F10",
        "s402_status": "PRIOR_CANDIDATE_SUPERSEDED",
        "s402_text": "Prior candidate: near grid C3-C5",
        "fabs_010_text": "No plan location",
        "fabs_010_role": "NOT_PRESENT",
        "human_confirmation": ["HC-10"],
        "classification": "HUMAN_CORRECTED",
        "explicit_on_s402": False,
        "promotion_allowed": False,
    },
    {
        "row_id": "CMP-15",
        "property": "Fabrication mark and quantity",
        "fact_id": "D41-F11",
        "s402_status": "ABSENT",
        "s402_text": "No mark or quantity on S402",
        "fabs_010_text": "Mark 010; qty 1; total weight 7.6 kg",
        "fabs_010_role": "FABRICATION_BOOKKEEPING_HUMAN_CONFIRMED",
        "human_confirmation": ["HC-11", "HC-12"],
        "classification": "HUMAN_CONFIRMED",
        "explicit_on_s402": False,
        "promotion_allowed": False,
    },
    {
        "row_id": "CMP-16",
        "property": "Drawing units",
        "fact_id": "D41-F20",
        "s402_status": "ABSENT",
        "s402_text": "Bare dimensions; no all-dimensions-in-mm note",
        "fabs_010_text": "Millimetre values (350, 250, 120, 20)",
        "fabs_010_role": "CONSISTENT_WITH_S402_DESIGN_REPRESENTATION",
        "human_confirmation": [],
        "classification": "UNRESOLVED",
        "explicit_on_s402": False,
        "promotion_allowed": False,
    },
    {
        "row_id": "CMP-17",
        "property": "FWAR definition",
        "fact_id": "D41-F21",
        "s402_status": "ABSENT_DEFINITION",
        "s402_text": "FWAR used in weld call-outs; no definition located",
        "fabs_010_text": "FABS writes F.W; no FWAR definition",
        "fabs_010_role": "NOT_PRESENT",
        "human_confirmation": ["HC-13"],
        "classification": "UNRESOLVED",
        "explicit_on_s402": False,
        "promotion_allowed": False,
    },
)

# ---------------------------------------------------------------------------
# Outstanding fabrication geometry and decisions
# ---------------------------------------------------------------------------
OUTSTANDING_GEOMETRY = (
    {
        "gap_id": "GAP-D41-CLEAT-OUTLINE",
        "fact_id": "D41-F13",
        "subject": "Cleat outline dimensions (width, height/length, shape, vertical position)",
        "why_missing": "S402 states '10mm WEB CLEAT' but dimensions no outline; Blair confirms the outline dimensions are not shown.",
        "reference_only_candidate": "FABS 010 PL023 80X10PL x 120 (not adopted; item-level authority unresolved)",
        "blocks": ["cleat detail", "weld path", "bolt positions"],
    },
    {
        "gap_id": "GAP-D41-CLEAT-HOLE-POSITIONS",
        "fact_id": "D41-F14",
        "subject": "Cleat hole positions and edge distances",
        "why_missing": "The two M16 bolt symbols carry no positions; Blair confirms the cleat hole positions are not shown.",
        "reference_only_candidate": "FABS 010 section A-A 60/48/50 (not adopted)",
        "blocks": ["bolt holes", "cleat detail"],
    },
    {
        "gap_id": "GAP-D41-BOLT-POSITIONS",
        "fact_id": "D41-F15",
        "subject": "Bolt positions and allocation",
        "why_missing": "No position dimensions or allocation in S402; Blair confirms the bolt positions are not shown.",
        "reference_only_candidate": "FABS 010 section A-A 60/48/50 (not adopted)",
        "blocks": ["bolt layout", "connection detail"],
    },
    {
        "gap_id": "GAP-D41-CHEMSET-HOLE-DIAMETER",
        "fact_id": "D41-F16",
        "subject": "Chemset hole diameter, hole type and anchor specification",
        "why_missing": "Design designates 4 - M16 CHEMSETS but prints no diameter, drill depth, anchor grade or hole type. The current general +4 mm allowance is not a project value and is not applied without checking hole type, governing specifications and engineering requirements.",
        "reference_only_candidate": "FABS 010 ALL HOLES 20 mm (not adopted)",
        "blocks": ["hole schedule", "fabrication drawing"],
    },
    {
        "gap_id": "GAP-D41-BOLT-HOLE-DIAMETER",
        "fact_id": "D41-F17",
        "subject": "Bolt hole diameter and hole type",
        "why_missing": "Design designates 2 - M16 8.8/S BOLTS but prints no diameter. The current general +4 mm allowance (M16 -> 20 mm arithmetic example) is not a D41 design value and is not applied without checking hole type, governing specifications and engineering requirements.",
        "reference_only_candidate": "FABS 010 ALL HOLES 20 mm (not adopted)",
        "blocks": ["hole schedule", "fabrication drawing"],
    },
    {
        "gap_id": "GAP-D41-WELD-PATH",
        "fact_id": "D41-F23",
        "subject": "Weld path and length",
        "why_missing": "The 6 mm all-around fillet is specified, but the path depends on the missing cleat outline.",
        "reference_only_candidate": "None",
        "blocks": ["weld schedule", "fabrication drawing"],
    },
    {
        "gap_id": "GAP-D41-STEEL-GRADE",
        "fact_id": "D41-F19",
        "subject": "Steel grade for plate, cleat and member",
        "why_missing": "No grade in the design set; Blair supplied no grade.",
        "reference_only_candidate": "FABS 010 STEEL GRADE 300+ (not adopted)",
        "blocks": ["material schedule", "fabrication drawing"],
    },
    {
        "gap_id": "GAP-D41-UNITS",
        "fact_id": "D41-F20",
        "subject": "Design drawing unit assertion",
        "why_missing": "Bare dimensions with local mm context only; no 'all dimensions in mm' note.",
        "reference_only_candidate": "FABS 010 uses millimetres (not a design unit assertion)",
        "blocks": ["dimensional fabrication output"],
    },
    {
        "gap_id": "GAP-D41-MEMBER-SETTING-OUT",
        "fact_id": "D41-F24",
        "subject": "Member orientation, connection face, level and exact setting-out",
        "why_missing": "D41 does not dimension the member section or its position; gridlines 5-6 is a location correction, not a setting-out.",
        "reference_only_candidate": "None",
        "blocks": ["assembly placement", "connection detail"],
    },
    {
        "gap_id": "GAP-D41-FWAR",
        "fact_id": "D41-F21",
        "subject": "FWAR definition",
        "why_missing": "FWAR is used but not defined in the general structural notes; Blair confirms this.",
        "reference_only_candidate": "None located",
        "blocks": ["weld notation interpretation"],
    },
)

DECISIONS_REQUIRED = (
    {
        "decision_id": "DEC-01",
        "owner": "ENGINEER",
        "topic": "Steel grade",
        "question": "What steel grade applies to the D41 plate, cleat and B14 member? FABS 010 says 300+, but no design grade is stated.",
        "blocks_fabrication": True,
    },
    {
        "decision_id": "DEC-02",
        "owner": "ENGINEER",
        "topic": "Hole diameters and hole type",
        "question": "Give the design hole diameter and type for the 4 x M16 chemset holes and the 2 x M16 8.8/S bolt holes separately. The current user clarification records a general +4 mm structural connection allowance, but it is not applied automatically: confirm the hole type, governing specifications and engineering requirement. The historical +2 mm normal / masonry-only exception is preserved as superseded.",
        "blocks_fabrication": True,
    },
    {
        "decision_id": "DEC-03",
        "owner": "ENGINEER_OR_DRAFTING",
        "topic": "Cleat outline and bolt positions",
        "question": "Provide the cleat outline, cleat hole positions, bolt positions, edge distances and allocation. FABS 010's PL023 80x10x120 and section A-A 60/48/50 may be the intended values, but they are not explicitly shown on S402 and are not adopted.",
        "blocks_fabrication": True,
    },
    {
        "decision_id": "DEC-04",
        "owner": "ENGINEER_OR_DRAFTING",
        "topic": "Member setting-out",
        "question": "State the B14 STRINGER orientation, connection face, level and exact setting-out at gridlines 5-6, and the number of occurrences.",
        "blocks_fabrication": True,
    },
    {
        "decision_id": "DEC-05",
        "owner": "ENGINEER",
        "topic": "Drawing units",
        "question": "Confirm that the design drawing dimensions are millimetres (or state the conversion basis).",
        "blocks_fabrication": True,
    },
    {
        "decision_id": "DEC-06",
        "owner": "ENGINEER",
        "topic": "FWAR definition",
        "question": "Define FWAR for the drawing set, or confirm the intended weld notation. The general structural notes do not define it.",
        "blocks_fabrication": False,
    },
    {
        "decision_id": "DEC-07",
        "owner": "ENGINEER",
        "topic": "FABS 010 item-level authority",
        "question": "For each FABS 010 value not explicit on S402 (PL023 80x10x120, section A-A 60/48/50, ALL HOLES 20 mm, STEEL GRADE 300+), state whether it is the approved design value or a fabrication decision. Blair confirms FABS 010 represents the approved engineering design while containing fabrication decisions; item-level classification remains open.",
        "blocks_fabrication": True,
    },
    {
        "decision_id": "DEC-08",
        "owner": "ENGINEER",
        "topic": "Engineering approval and fabrication release",
        "question": "No engineering approval or fabrication release exists. Approve only after the geometry and material decisions above are closed.",
        "blocks_fabrication": True,
    },
)

# ---------------------------------------------------------------------------
# FABS 010 register
# ---------------------------------------------------------------------------
FABS_010_REGISTER = {
    "document": {
        "document_id": "DOC-03",
        "document": "FABS.pdf",
        "page": 10,
        "sheet": "010",
        "revision": "2",
        "issue": "ISSUED FOR FABRICATION 30/04/18",
        "contract": "1129",
        "authoring_party": "WMF Draughting / Fabrication Solutions Ltd (client Urban Fabrication)",
        "postdates_design": "S402 rev B (23.02.18)",
        "not_a_design_revision": True,
    },
    "human_authority_statement": {
        "source": "Blair",
        "confirmation_id": "HC-17",
        "represents_approved_engineering_design": True,
        "contains_fabrication_decisions_not_explicitly_shown_on_structural_drawings": True,
        "engineering_approval": False,
        "item_level_classification": "UNRESOLVED",
    },
    "represented_values": [
        {
            "property": "plate",
            "text": "250X10FL x 350 LENGTH; 10 mm flat plate, 350 long",
            "explicit_on_s402": "DERIVED/EXPLICIT",
            "classification": "APPROVED_DESIGN_REPRESENTATION_CONSISTENT_WITH_S402",
        },
        {
            "property": "cleat",
            "text": "PL023 80X10PL, length 120, qty 1",
            "explicit_on_s402": False,
            "classification": "NOT_EXPLICIT_ON_S402_UNCLASSIFIED_DESIGN_OR_FABRICATION_DECISION",
        },
        {
            "property": "cleat_section",
            "text": "SECTION A-A 60/48/50",
            "explicit_on_s402": False,
            "classification": "NOT_EXPLICIT_ON_S402_UNCLASSIFIED_DESIGN_OR_FABRICATION_DECISION",
        },
        {
            "property": "holes",
            "text": "ALL HOLES 20 mm DIAM UNO",
            "explicit_on_s402": False,
            "classification": "FABRICATION_CONVENTION_OR_PRACTICE_NOT_EXPLICIT_ON_S402",
        },
        {
            "property": "welds",
            "text": "ALL WELDS 6 mm CONT. F.W (SP E48XX)UNO",
            "explicit_on_s402": "CONSISTENT",
            "classification": "APPROVED_DESIGN_REPRESENTATION_CONSISTENT_WITH_S402",
        },
        {
            "property": "grade",
            "text": "STEEL GRADE 300+",
            "explicit_on_s402": False,
            "classification": "NOT_EXPLICIT_ON_S402_UNCLASSIFIED_DESIGN_OR_FABRICATION_DECISION",
        },
        {
            "property": "mark_quantity",
            "text": "Mark 010, qty 1, total weight 7.6 kg",
            "explicit_on_s402": False,
            "classification": "FABRICATION_BOOKKEEPING_HUMAN_CONFIRMED",
        },
    ],
    "promotion_policy": {
        "fabs_010_is_generation_evidence": False,
        "design_authority": False,
        "explicit_on_s402_values_may_be_used": True,
        "non_explicit_values_require_item_level_confirmation": True,
        "statement": (
            "Blair's statement about FABS 010 is recorded as human-confirmed "
            "authority, not as a blanket promotion. Values not explicit on S402 "
            "remain unadopted until classified and confirmed."
        ),
    },
}

# ---------------------------------------------------------------------------
# Readiness assessment
# ---------------------------------------------------------------------------
READINESS = {
    "milestone": MILESTONE,
    "gate": "REFUSED",
    "engineering_review_candidate": False,
    "partial_controlled_geometry_draft_permitted": True,
    "fabrication_ready": False,
    "engineering_approved": False,
    "confirmed_this_milestone": [
        "Plate dimensions 350 x 250 x 10 mm (HC-01; derived from S402 and human-confirmed).",
        "Bolt designation M16 (HC-02; direct and human-confirmed).",
        "Cleat thickness 10 mm (HC-03; direct text and human-confirmed).",
        "Weld specification 6 mm (HC-07; direct symbol/note and human-confirmed).",
        "Member B14 = 150UB18 STRINGER (HC-08/HC-09; human-confirmed).",
        "B14 location corrected to gridlines 5-6 (HC-10; human-corrected, prior C3-C5 preserved).",
        "Fabrication mark 010 and quantity 1 (HC-11/HC-12; human-confirmed).",
        "Blair's hole-sizing statement is preserved as superseded; the current user clarification records a general +4 mm structural connection allowance (HC-18).",
        "FABS 010 authority statement recorded with its caveat (HC-17).",
    ],
    "still_blocking": [
        "Cleat outline dimensions.",
        "Cleat hole positions.",
        "Bolt positions and allocation.",
        "Chemset hole diameter, hole type and anchor specification.",
        "Bolt hole diameter and hole type.",
        "Weld path and length.",
        "Steel grade.",
        "Design drawing unit assertion.",
        "Member orientation and exact setting-out.",
        "Engineering approval and fabrication release.",
    ],
    "seven_item_status": [
        {
            "field_id": "steel_grade",
            "title": "Steel grade",
            "status": "UNRESOLVED",
            "human_confirmation": None,
            "detail": "Blair supplied no grade. FABS 010's 300+ is represented but unclassified at item level.",
            "gate_eligible": False,
        },
        {
            "field_id": "hole_diameter_and_spec",
            "title": "Hole diameter and hole specification",
            "status": "PARTIAL_CONVENTION_RECORDED",
            "human_confirmation": ["HC-18"],
            "detail": "The M16 designation and the current general +4 mm structural connection allowance (M16 -> 20 mm arithmetic example) are recorded, but the allowance is not applied automatically and no project hole diameter, hole type, governing specification or anchor specification is confirmed. The historical +2 mm/masonry statement is preserved as superseded.",
            "gate_eligible": False,
        },
        {
            "field_id": "cleat_outline_and_dimensions",
            "title": "Cleat outline and dimensions",
            "status": "PARTIAL_THICKNESS_ONLY",
            "human_confirmation": ["HC-03", "HC-04"],
            "detail": "Cleat thickness 10 mm is confirmed. The outline and hole positions are confirmed absent from the design drawing.",
            "gate_eligible": False,
        },
        {
            "field_id": "bolt_positions_and_allocation",
            "title": "Bolt positions and allocation",
            "status": "UNRESOLVED",
            "human_confirmation": ["HC-06"],
            "detail": "Blair confirms the positions are not shown. FABS 010 section A-A is not adopted.",
            "gate_eligible": False,
        },
        {
            "field_id": "fabrication_mark_and_quantity",
            "title": "Fabrication mark and quantity",
            "status": "HUMAN_CONFIRMED",
            "human_confirmation": ["HC-11", "HC-12"],
            "detail": "Mark 010 and quantity 1 are confirmed by a named human source, but not by a signed engineering confirmation.",
            "gate_eligible": False,
        },
        {
            "field_id": "member_b14_150ub18_occurrence",
            "title": "Member B14 / 150UB18 occurrence",
            "status": "HUMAN_CORRECTED_CONFIRMED",
            "human_confirmation": ["HC-08", "HC-09", "HC-10"],
            "detail": "B14 STRINGER = 150UB18 at gridlines 5-6; prior C3-C5 preserved as superseded. Exact setting-out remains open.",
            "gate_eligible": False,
        },
        {
            "field_id": "drawing_units",
            "title": "Drawing units",
            "status": "UNRESOLVED",
            "human_confirmation": None,
            "detail": "Blair's values are in millimetres, but no design unit assertion is confirmed.",
            "gate_eligible": False,
        },
    ],
    "counts": {
        "seven_items": 7,
        "human_confirmed_or_corrected": 2,
        "partial": 2,
        "unresolved": 3,
        "gate_eligible": 0,
    },
    "release_gate_note": (
        "The M1.33 release gate required seven CONFIRMED/CORRECTED fields with "
        "engineer-signed or issued-design evidence. Blair's confirmations are "
        "human-supplied evidence, not signed engineering confirmations, and the "
        "release-critical geometry is still missing. The gate therefore remains "
        "REFUSED."
    ),
    "verdict": VERDICT,
}

# ---------------------------------------------------------------------------
# Confirmed / derived / inferred / unresolved summary
# ---------------------------------------------------------------------------
KNOWLEDGE_STATUS = {
    "confirmed_directly_on_s402_or_s001": [
        "Plate thickness 10 mm: S402 text '10mm PL' + human confirmation.",
        "Bolt designation M16: S402 text '4 - M16 CHEMSETS' and '2 - M16 8.8/S BOLTS' + human confirmation.",
        "Cleat thickness 10 mm: S402 text '10mm WEB CLEAT' + human confirmation.",
        "Weld specification 6 mm fillet, all around: S402 size-6 symbol + S001 STEELWORK note 4 + human confirmation.",
    ],
    "derived_from_s402_explicit_dimensions": [
        "Plate outline 350 x 250 mm: 170+150+30 horizontal and 40+170+40 vertical.",
        "Four hole centres (170,40), (320,40), (170,210), (320,210): fixed by the two explicit chains.",
    ],
    "confirmed_by_human_source_not_signed_engineering": [
        "Blair's plate envelope 350 x 250 x 10 mm.",
        "Blair's M16 bolt designation, cleat thickness 10 mm and 6 mm weld specification.",
        "B14 STRINGER = 150UB18 at gridlines 5-6 (prior C3-C5 preserved as superseded).",
        "Fabrication mark 010 and quantity 1.",
        "FABS 010 represents the approved engineering design while containing fabrication decisions not explicitly shown on S402.",
    ],
    "recorded_convention_not_project_value": [
        "The current user clarification records a general +4 mm structural connection hole allowance (M16 -> 20 mm arithmetic example).",
        "The historical +2 mm normal / +4 mm masonry-only rule is preserved as superseded evidence, not as the current rule.",
        "The +4 mm allowance is not applied automatically; hole type, governing specifications and engineering requirements must be checked.",
        "Neither rule is applied to D41; the project hole diameter remains unresolved.",
    ],
    "inferred_explicitly_not_adopted": [
        "FABS 010's 'ALL HOLES 20 mm DIAM UNO' is arithmetically M16 + 4 mm, consistent with the current general allowance.",
        "Arithmetic consistency is not an application: the D41 hole type, governing specification and engineering requirement are not established.",
        "No FABS 010 value not explicit on S402 is adopted.",
    ],
    "unresolved": [
        "Cleat outline dimensions.",
        "Cleat hole positions and edge distances.",
        "Bolt positions and allocation.",
        "Chemset hole diameter, hole type and anchor specification.",
        "Bolt hole diameter and hole type.",
        "Weld path and length.",
        "Steel grade.",
        "Design drawing unit assertion.",
        "Member orientation, connection face, level and exact setting-out.",
        "FWAR definition.",
        "Item-level classification of FABS 010 values as design representation or fabrication decision.",
        "Engineering approval and fabrication release.",
    ],
}

# ---------------------------------------------------------------------------
# Documentary observations (kept outside FACTS so they cannot be mistaken for
# project values)
# ---------------------------------------------------------------------------
DOCUMENTARY_OBSERVATIONS = (
    {
        "observation_id": "DOC-OBS-01",
        "subject": "FWAR definition",
        "observation": "FWAR is used in weld call-outs but is not defined in the S001 general structural notes. Blair confirms this.",
        "supporting_search": "S001 p2 OCR shows GENERAL / STEELWORK notes and SOME COMMON ABBREVIATIONS (FILLET WELD, DOUBLE BEVEL BUTT WELD) but no FWAR entry.",
        "status": "UNRESOLVED",
    },
    {
        "observation_id": "DOC-OBS-02",
        "subject": "Applicable standards and general fabrication notes section",
        "observation": "Blair reports that the drawings contain an 'Applicable standards and general fabrication notes' section.",
        "supporting_search": "No exact heading of that name was located in the S001 OCR. The nearest located material is S001 STANDARD NOTES & DETAILS and the FABS 010 GENERAL NOTES block.",
        "status": "HUMAN_REPORTED_HEADING_NOT_LOCATED",
    },
    {
        "observation_id": "DOC-OBS-03",
        "subject": "FABS 010 hole note",
        "observation": "FABS 010 states ALL HOLES 20 mm DIAM UNO. Under the current user clarification that is M16 + 4 mm, the general structural connection allowance. The allowance is not applied automatically and the D41 hole type, governing specification and engineering requirement are not established, so this is an arithmetic observation, not an application. The historical masonry-only exception is preserved as superseded.",
        "supporting_search": "FABS.pdf text layer, sheet 010 rev 2.",
        "status": "OBSERVATION_NOT_APPLIED",
    },
    {
        "observation_id": "DOC-OBS-04",
        "subject": "S001 page identity",
        "observation": "The M1.36 brief cites S001 at PDF page 3. The accepted M1.32/M1.31 source inventory and OCR place S001 at PDF page 2 and S100 at PDF page 3. This report retains the accepted page-2 identity rather than silently renumbering the source.",
        "supporting_search": "M1.32 source_inventory.json / M1.31 PAGES; /tmp/m1_23/ocr300/page-02.png.ocr.json contains the S001 STANDARD NOTES & DETAILS content. S402 at page 13 and S101 at page 4 agree with the brief.",
        "status": "BRIEF_PAGINATION_DISCREPANCY_RECORDED",
    },
)


class ProvenanceError(RuntimeError):
    """Raised when a pinned input cannot be verified."""


def _canonical(payload: Any) -> bytes:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False).encode("utf-8")


def model_fingerprint(model: Mapping[str, Any]) -> str:
    payload = {k: v for k, v in model.items()
               if k not in ("fingerprint", "generated_at_utc")}
    return hashlib.sha256(_canonical(payload)).hexdigest()


def sha256_file(path: str | Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def verify_pinned_inputs() -> list[str]:
    """Return a list of provenance failures for the pinned inputs.

    Missing optional milestone outputs are reported; a changed hash is always
    a failure.  The caller decides whether to stop the build.
    """
    problems: list[str] = []
    for name, pin in SOURCE_PINS.items():
        path = Path(pin["path"])
        if not path.exists():
            problems.append(f"{name}: missing {path}")
            continue
        digest = sha256_file(path)
        if digest != pin["sha256"]:
            problems.append(
                f"{name}: sha256 {digest} does not match pinned {pin['sha256']}")
    return problems


def _human_by_id() -> dict[str, dict]:
    return {item["confirmation_id"]: item for item in HUMAN_CONFIRMATIONS}


def _facts_by_id() -> dict[str, dict]:
    return {item["fact_id"]: item for item in FACTS}


def build_model(generated_at_utc: str | None = None) -> dict:
    """Build the deterministic M1.36 model.

    The returned model is a plain, JSON-serialisable dict.  It is a report of
    evidence, not an engineering approval.
    """
    facts = copy.deepcopy(list(FACTS))
    human = copy.deepcopy(list(HUMAN_CONFIRMATIONS))
    comparisons = copy.deepcopy(list(S402_VS_FABS_010))
    outstanding = copy.deepcopy(list(OUTSTANDING_GEOMETRY))
    decisions = copy.deepcopy(list(DECISIONS_REQUIRED))

    human_index = {item["confirmation_id"]: item for item in human}
    fact_index = {item["fact_id"]: item for item in facts}

    # Every human reference must resolve; a dangling citation is a build error.
    unresolved_refs = []
    for item in human:
        for fact_id in item["affects"]:
            if fact_id not in fact_index:
                unresolved_refs.append(
                    f"{item['confirmation_id']} -> {fact_id}")
    for fact in facts:
        for confirmation_id in fact["human"]:
            if confirmation_id not in human_index:
                unresolved_refs.append(
                    f"{fact['fact_id']} -> {confirmation_id}")
    if unresolved_refs:
        raise ProvenanceError(
            "unresolved cross-references: " + ", ".join(unresolved_refs))

    model = {
        "schema": SCHEMA,
        "version": VERSION,
        "milestone": MILESTONE,
        "generated_at_utc": generated_at_utc or _now(),
        "subject": copy.deepcopy(SUBJECT),
        "information_source": copy.deepcopy(INFORMATION_SOURCE),
        "classification_vocabulary": list(CLASSIFICATIONS),
        "resolution_vocabulary": list(RESOLUTIONS),
        "human_confirmation_register": {
            "source": copy.deepcopy(INFORMATION_SOURCE),
            "confirmations": human,
            "count": len(human),
            "summary": {
                "confirmation_source": (
                    "Blair (HC-01..HC-17) and the M1.37 user clarification (HC-18)"
                ),
                "sources": [
                    "Blair — M1.36 human confirmations",
                    "User clarification supplied for M1.37 — HC-18",
                ],
                "signed_engineering_confirmation": False,
                "design_authority": False,
                "topics": [item["topic"] for item in human],
            },
        },
        "evidence_register": {
            "facts": facts,
            "count": len(facts),
            "summary": _evidence_summary(facts),
        },
        "fabs_010_register": copy.deepcopy(FABS_010_REGISTER),
        "b14_correction": copy.deepcopy(B14_CORRECTION),
        "hole_sizing_rule": copy.deepcopy(HOLE_SIZING_RULE),
        "m136_correction": copy.deepcopy(M136_CORRECTION),
        "s402_vs_fabs_010": {
            "rows": comparisons,
            "count": len(comparisons),
            "summary": _comparison_summary(comparisons),
        },
        "outstanding_fabrication_geometry": {
            "items": outstanding,
            "count": len(outstanding),
            "summary": {
                "blocking_items": sum(
                    1 for item in outstanding
                    if fact_index.get(item["fact_id"], {}).get("blocking")),
                "subjects": [item["subject"] for item in outstanding],
            },
        },
        "decisions_required": decisions,
        "knowledge_status": copy.deepcopy(KNOWLEDGE_STATUS),
        "documentary_observations": copy.deepcopy(list(DOCUMENTARY_OBSERVATIONS)),
        "readiness": copy.deepcopy(READINESS),
        "controls": {
            "source_evidence_preserved": True,
            "prior_b14_location_preserved": True,
            "hole_convention_not_applied_to_d41": True,
            "fabs_010_not_promoted_blanket": True,
            "no_invented_geometry": True,
            "no_engineering_approval": True,
            "no_fabrication_release": True,
            "no_database_or_deployment_change": True,
        },
    }
    model["fingerprint"] = model_fingerprint(model)
    return model


def _evidence_summary(facts: list[Mapping[str, Any]]) -> dict:
    by_resolution: dict[str, int] = {}
    by_classification: dict[str, int] = {}
    for fact in facts:
        by_resolution[fact["resolution"]] = \
            by_resolution.get(fact["resolution"], 0) + 1
        by_classification[fact["classification"]] = \
            by_classification.get(fact["classification"], 0) + 1
    return {
        "by_resolution": dict(sorted(by_resolution.items())),
        "by_classification": dict(sorted(by_classification.items())),
        "blocking_fact_ids": [
            fact["fact_id"] for fact in facts if fact["blocking"]],
    }


def _comparison_summary(rows: list[Mapping[str, Any]]) -> dict:
    explicit = [row for row in rows if row["explicit_on_s402"]]
    represented_not_explicit = [
        row for row in rows
        if not row["explicit_on_s402"]
        and row["fabs_010_role"].startswith("REPRESENTED_IN_FABS_010")]
    return {
        "rows": len(rows),
        "explicit_on_s402": len(explicit),
        "represented_in_fabs_010_not_explicit_on_s402": len(
            represented_not_explicit),
        "promotion_allowed_rows": [
            row["row_id"] for row in rows if row["promotion_allowed"]],
    }


def validate_model(model: Mapping[str, Any]) -> list[str]:
    """Return every reason the model over-claims or contradicts the evidence.

    The checks are deliberately blunt: they reject the specific promotions this
    milestone exists to prevent.
    """
    problems: list[str] = []

    if model.get("schema") != SCHEMA:
        problems.append("schema mismatch")
    if model.get("milestone") != MILESTONE:
        problems.append("milestone mismatch")

    source = model.get("information_source") or {}
    if source.get("name") != "Blair":
        problems.append("information_source is not Blair")
    if source.get("signed_engineering_confirmation") is not False:
        problems.append("human confirmation is presented as signed engineering confirmation")
    if source.get("design_authority") is not False:
        problems.append("human confirmation is presented as design authority")

    confirmations = (model.get("human_confirmation_register") or {}).get(
        "confirmations") or []
    if not confirmations:
        problems.append("human confirmation register is empty")
    seen_ids = set()
    for item in confirmations:
        cid = item.get("confirmation_id")
        if cid in seen_ids:
            problems.append(f"{cid}: duplicate confirmation id")
        seen_ids.add(cid)
        if item.get("source") and item.get("source") != "Blair":
            problems.append(f"{cid}: source is not Blair")
        if item.get("signed_engineering_confirmation", False) is not False:
            problems.append(f"{cid}: claims a signed engineering confirmation")

    # B14 correction: prior preserved, corrected value present.
    b14 = model.get("b14_correction") or {}
    prior = b14.get("prior") or {}
    corrected = b14.get("corrected") or {}
    if prior.get("location") != "C3-C5":
        problems.append("B14 prior location C3-C5 was not preserved")
    if prior.get("preserved") is not True:
        problems.append("B14 prior reading is not marked preserved")
    if prior.get("preserved_status") != "SUPERSEDED_PRESERVED":
        problems.append("B14 prior reading is not SUPERSEDED_PRESERVED")
    if corrected.get("location") != "gridlines 5-6":
        problems.append("B14 corrected location is not gridlines 5-6")
    if corrected.get("section") != "150UB18":
        problems.append("B14 section is not 150UB18")
    if corrected.get("name") != "B14 STRINGER":
        problems.append("B14 name is not B14 STRINGER")

    # Hole rule: the CURRENT +4 mm clarification recorded, the HISTORICAL
    # +2 mm/masonry statement preserved as superseded, and neither applied.
    rule = model.get("hole_sizing_rule") or {}
    current = rule.get("current_rule") or {}
    historical = rule.get("historical_rule") or {}
    if current.get("allowance_mm") != 4:
        problems.append("current hole allowance is not 4 mm")
    if (current.get("example") or {}).get("hole_mm") != 20:
        problems.append("current hole allowance M16 example is not 20 mm")
    if current.get("confirmation_id") != "HC-18":
        problems.append("current hole allowance is not attributed to HC-18")
    if historical.get("status") != "SUPERSEDED_PRESERVED":
        problems.append("historical hole rule is not SUPERSEDED_PRESERVED")
    if historical.get("normal_allowance_mm") != 2:
        problems.append("historical hole rule normal allowance is not 2 mm")
    if (historical.get("normal_example") or {}).get("hole_mm") != 18:
        problems.append("historical hole rule M16 example is not 18 mm")
    if historical.get("masonry_exception_mm") != 4:
        problems.append("historical hole rule masonry allowance is not 4 mm")
    if historical.get("superseded_by") != "HC-18":
        problems.append("historical hole rule is not superseded by HC-18")
    if not current.get("application_conditions"):
        problems.append("current hole allowance has no application conditions")
    if rule.get("applied_to_d41") is not False:
        problems.append("hole convention is applied to D41")
    if rule.get("is_engineering_standard") is not False:
        problems.append("hole convention is presented as an engineering standard")
    if rule.get("d41_project_hole_diameter") is not None:
        problems.append("hole convention supplied a project hole diameter")

    correction = model.get("m136_correction") or {}
    if correction.get("historical_statement_preserved") is not True:
        problems.append("historical hole statement was not preserved")
    if correction.get("historical_statement_deleted") is not False:
        problems.append("historical hole statement was deleted")
    if correction.get("d41_gate_changed") is not False:
        problems.append("hole correction changed the D41 gate")
    if correction.get("d41_gate") != "REFUSED":
        problems.append("hole correction set the D41 gate to PASS")
    if correction.get("current_confirmation_id") != "HC-18":
        problems.append("hole correction does not name HC-18")
    if len(correction.get("previous_locations") or []) < 10:
        problems.append("hole correction did not enumerate previous locations")

    facts = (model.get("evidence_register") or {}).get("facts") or []
    fact_index = {fact.get("fact_id"): fact for fact in facts}
    if not facts:
        problems.append("evidence register is empty")
    for fact in facts:
        fid = fact.get("fact_id", "?")
        if fact.get("resolution") not in RESOLUTIONS:
            problems.append(f"{fid}: unknown resolution {fact.get('resolution')!r}")
        if fact.get("classification") not in CLASSIFICATIONS:
            problems.append(
                f"{fid}: unknown classification {fact.get('classification')!r}")

    # The missing geometry must remain missing.
    for fid in ("D41-F13", "D41-F14", "D41-F15", "D41-F16", "D41-F17",
                "D41-F23", "D41-F24"):
        fact = fact_index.get(fid) or {}
        if fact.get("value") is not None:
            problems.append(f"{fid}: missing geometry was populated")

    # A design hole diameter must never appear as a fact value.
    for fid in ("D41-F16", "D41-F17"):
        value = (fact_index.get(fid) or {}).get("value")
        if value in (18, 20):
            problems.append(f"{fid}: hole diameter {value} was adopted")

    # The convention fact is the only place 18/20 may appear, and only as examples.
    convention = fact_index.get("D41-F28") or {}
    convention_value = convention.get("value") or {}
    if convention_value.get("applied_to_d41") is True:
        problems.append("D41-F28: convention is applied to D41")

    # FABS 010 must never be promoted blanket.
    fabs = model.get("fabs_010_register") or {}
    policy = fabs.get("promotion_policy") or {}
    if policy.get("fabs_010_is_generation_evidence") is not False:
        problems.append("FABS 010 is promoted to generation evidence")
    if policy.get("design_authority") is not False:
        problems.append("FABS 010 is promoted to design authority")
    statement = fabs.get("human_authority_statement") or {}
    if statement.get("engineering_approval") is not False:
        problems.append("FABS 010 authority statement claims engineering approval")
    for item in fabs.get("represented_values") or []:
        if item.get("classification") not in FABS_VALUE_CLASSIFICATIONS:
            problems.append(
                f"FABS 010 represented value {item.get('property')!r} is not "
                "classified as design representation, unclassified or "
                "fabrication convention")
        if (not item.get("explicit_on_s402")
                and item.get("classification") ==
                "APPROVED_DESIGN_REPRESENTATION_CONSISTENT_WITH_S402"):
            problems.append(
                f"FABS 010 represented value {item.get('property')!r} is "
                "promoted to design representation without being explicit on S402")

    # Comparison rows: nothing not explicit on S402 may be promoted.
    rows = (model.get("s402_vs_fabs_010") or {}).get("rows") or []
    if not rows:
        problems.append("S402 vs FABS 010 comparison is empty")
    for row in rows:
        if row.get("explicit_on_s402") is False and row.get("promotion_allowed"):
            problems.append(
                f"{row.get('row_id')}: non-explicit FABS 010 value promoted")
        if row.get("fabs_010_role") not in FABS_ROLES:
            problems.append(
                f"{row.get('row_id')}: unknown FABS role {row.get('fabs_010_role')!r}")

    # Readiness must refuse.
    readiness = model.get("readiness") or {}
    if readiness.get("gate") != "REFUSED":
        problems.append("readiness gate is not REFUSED")
    if readiness.get("fabrication_ready") is not False:
        problems.append("model claims fabrication readiness")
    if readiness.get("engineering_approved") is not False:
        problems.append("model claims engineering approval")
    if readiness.get("engineering_review_candidate") is not False:
        problems.append("model claims an engineering-review candidate")
    if readiness.get("verdict") != VERDICT:
        problems.append("readiness verdict mismatch")
    for item in readiness.get("seven_item_status") or []:
        if item.get("gate_eligible"):
            problems.append(
                f"{item.get('field_id')}: field is gate-eligible without signed engineering evidence")

    # Documentary observations: FWAR unresolved.
    observations = model.get("documentary_observations") or []
    fwar = [item for item in observations if item.get("subject") == "FWAR definition"]
    if not fwar or fwar[0].get("status") != "UNRESOLVED":
        problems.append("FWAR definition is not recorded as unresolved")

    knowledge = model.get("knowledge_status") or {}
    if not knowledge.get("inferred_explicitly_not_adopted"):
        problems.append("inferred-but-not-adopted observations are missing")
    if not knowledge.get("unresolved"):
        problems.append("unresolved knowledge list is missing")

    return problems


def report_markdown(model: Mapping[str, Any]) -> str:
    """Render the M1.36 evidence and decision report as Markdown."""
    lines: list[str] = []
    subject = model.get("subject") or {}
    readiness = model.get("readiness") or {}
    lines.append("# M1.36 — D41 human evidence and fabrication decision report")
    lines.append("")
    lines.append(f"**Subject:** {subject.get('detail_id')} / "
                 f"{subject.get('component_id')} — "
                 f"{subject.get('sheet')} rev {subject.get('revision')} "
                 f"p{subject.get('page')}, {subject.get('designation')}")
    lines.append("")
    lines.append(f"**Verdict:** {readiness.get('verdict')}")
    lines.append("")
    lines.append("This is an evidence and decision report. It is not an "
                 "engineering-approved fabrication drawing and it does not "
                 "release D41 for fabrication.")
    lines.append("")

    lines.append("## 1. Information source and authority")
    lines.append("")
    source = model.get("information_source") or {}
    lines.append(f"- Source: {source.get('name')} ({source.get('date')})")
    lines.append(f"- Channel: {source.get('channel')}")
    lines.append(f"- Signed engineering confirmation: "
                 f"{source.get('signed_engineering_confirmation')}")
    lines.append(f"- Design authority: {source.get('design_authority')}")
    lines.append("")

    lines.append("## 2. Human-confirmation register")
    lines.append("")
    lines.append("| ID | Topic | Statement | Scope |")
    lines.append("|---|---|---|---|")
    for item in (model.get("human_confirmation_register") or {}).get(
            "confirmations") or []:
        lines.append(
            f"| {item['confirmation_id']} | {item['topic']} | "
            f"{item['statement']} | {item['scope']} |")
    lines.append("")

    lines.append("## 3. Updated D41 evidence register")
    lines.append("")
    lines.append("| Fact | Property | Value | Resolution | Classification | Blocking |")
    lines.append("|---|---|---|---|---|---|")
    facts = (model.get("evidence_register") or {}).get("facts") or []
    for fact in facts:
        value = fact.get("value")
        if isinstance(value, (dict, list)):
            value_text = "structured"
        elif value is None:
            value_text = "—"
        else:
            value_text = str(value)
        lines.append(
            f"| {fact['fact_id']} | {fact['property']} | {value_text} | "
            f"{fact['resolution']} | {fact['classification']} | "
            f"{'YES' if fact.get('blocking') else 'no'} |")
    lines.append("")

    lines.append("## 4. Corrected B14 member and location")
    lines.append("")
    b14 = model.get("b14_correction") or {}
    lines.append(f"- Prior reading: {b14.get('prior', {}).get('location')} "
                 f"({b14.get('prior', {}).get('status')}; preserved as "
                 f"{b14.get('prior', {}).get('preserved_status')}).")
    lines.append(f"- Corrected reading: {b14.get('corrected', {}).get('name')}, "
                 f"{b14.get('corrected', {}).get('section')}, "
                 f"{b14.get('corrected', {}).get('location')} "
                 f"({b14.get('corrected', {}).get('status')}).")
    lines.append(f"- Residual unknowns: "
                 f"{'; '.join(b14.get('residual_unknowns') or [])}.")
    lines.append("")

    lines.append("## 5. Hole-sizing rule (current clarification and historical)")
    lines.append("")
    rule = model.get("hole_sizing_rule") or {}
    current = rule.get("current_rule") or {}
    historical = rule.get("historical_rule") or {}
    lines.append(f"- Rule: {rule.get('statement')}")
    lines.append(f"- **Current ({current.get('confirmation_id')}, "
                 f"{current.get('date')}):** general structural connection "
                 f"allowance bolt + {current.get('allowance_mm')} mm "
                 f"(M16 -> {(current.get('example') or {}).get('hole_mm')} mm).")
    lines.append(f"- **Historical ({historical.get('status')}):** "
                 f"+{historical.get('normal_allowance_mm')} mm normal "
                 f"(M16 -> {(historical.get('normal_example') or {}).get('hole_mm')} mm), "
                 f"masonry-only +{historical.get('masonry_exception_mm')} mm. "
                 f"Superseded by {historical.get('superseded_by')} on "
                 f"{historical.get('superseded_on')}.")
    lines.append(f"- Application conditions: "
                 f"{'; '.join(current.get('application_conditions') or [])}")
    lines.append(f"- Applied to D41: {rule.get('applied_to_d41')}. "
                 f"D41 project hole diameter: {rule.get('d41_project_hole_diameter')}.")
    lines.append("")
    for observation in rule.get("observations") or []:
        lines.append(f"- {observation}")
    lines.append("")

    lines.append("## 6. S402 versus FABS 010")
    lines.append("")
    lines.append("| Row | Property | S402 | FABS 010 | FABS role | Explicit on S402 |")
    lines.append("|---|---|---|---|---|---|")
    for row in (model.get("s402_vs_fabs_010") or {}).get("rows") or []:
        lines.append(
            f"| {row['row_id']} | {row['property']} | {row['s402_text']} | "
            f"{row['fabs_010_text']} | {row['fabs_010_role']} | "
            f"{'YES' if row['explicit_on_s402'] else 'no'} |")
    lines.append("")
    lines.append("FABS 010 represents the approved engineering design according "
                 "to Blair, but it also contains fabrication decisions not "
                 "explicitly shown on S402. Nothing not explicit on S402 is "
                 "promoted by this report.")
    lines.append("")

    lines.append("## 7. Outstanding fabrication geometry")
    lines.append("")
    for item in (model.get("outstanding_fabrication_geometry") or {}).get(
            "items") or []:
        lines.append(f"- **{item['gap_id']}** — {item['subject']}. "
                     f"{item['why_missing']}")
    lines.append("")

    lines.append("## 8. Decisions still required")
    lines.append("")
    for item in model.get("decisions_required") or []:
        lines.append(f"- **{item['decision_id']} ({item['owner']})** — "
                     f"{item['topic']}: {item['question']}")
    lines.append("")

    lines.append("## 9. Readiness assessment")
    lines.append("")
    lines.append(f"- Release gate: **{readiness.get('gate')}**")
    lines.append(f"- Fabrication ready: **{readiness.get('fabrication_ready')}**")
    lines.append(f"- Engineering approved: **{readiness.get('engineering_approved')}**")
    lines.append(f"- Partial controlled geometry draft permitted: "
                 f"{readiness.get('partial_controlled_geometry_draft_permitted')}")
    lines.append("")
    lines.append("### Seven-item status")
    lines.append("")
    lines.append("| Item | Status | Gate eligible | Detail |")
    lines.append("|---|---|---|---|")
    for item in readiness.get("seven_item_status") or []:
        lines.append(
            f"| {item['title']} | {item['status']} | "
            f"{'YES' if item.get('gate_eligible') else 'no'} | "
            f"{item['detail']} |")
    lines.append("")

    lines.append("## 10. Documentary observations")
    lines.append("")
    for item in model.get("documentary_observations") or []:
        lines.append(f"- **{item['subject']}** — {item['observation']} "
                     f"Status: {item['status']}.")
    lines.append("")

    lines.append("## 11. What is confirmed, derived, inferred and unresolved")
    lines.append("")
    knowledge = model.get("knowledge_status") or {}
    labels = (
        ("confirmed_directly_on_s402_or_s001",
         "Confirmed directly on S402/S001"),
        ("derived_from_s402_explicit_dimensions",
         "Derived from S402 explicit dimensions"),
        ("confirmed_by_human_source_not_signed_engineering",
         "Confirmed by Blair (human evidence, not signed engineering)"),
        ("recorded_convention_not_project_value",
         "Recorded convention (not a project value)"),
        ("inferred_explicitly_not_adopted",
         "Inferred, explicitly not adopted"),
        ("unresolved", "Unresolved"),
    )
    for key, label in labels:
        values = knowledge.get(key) or []
        lines.append(f"- **{label}:** " + " ".join(values))
    lines.append("")
    lines.append("---")
    lines.append("")
    lines.append("**Controls:** No production database, migration, deployment, "
                 "commit, push, reset, clean or stash was performed. No existing "
                 "milestone artefact was overwritten. D41 is not fabrication-ready "
                 "and is not engineering-approved.")
    return "\n".join(lines) + "\n"


def comparison_csv(model: Mapping[str, Any]) -> str:
    """Render the S402 vs FABS 010 comparison as CSV text."""
    rows = (model.get("s402_vs_fabs_010") or {}).get("rows") or []
    header = ["row_id", "property", "s402_status", "s402_text",
              "fabs_010_text", "fabs_010_role", "human_confirmation",
              "classification", "explicit_on_s402", "promotion_allowed"]
    lines = [",".join(header)]
    for row in rows:
        values = [
            row["row_id"],
            row["property"],
            row["s402_status"],
            row["s402_text"],
            row["fabs_010_text"],
            row["fabs_010_role"],
            "|".join(row["human_confirmation"]),
            row["classification"],
            "true" if row["explicit_on_s402"] else "false",
            "true" if row["promotion_allowed"] else "false",
        ]
        escaped = []
        for value in values:
            text = str(value).replace('"', '""')
            if any(ch in text for ch in (",", '"', "\n")):
                text = f'"{text}"'
            escaped.append(text)
        lines.append(",".join(escaped))
    return "\n".join(lines) + "\n"
