"""M1.26 — structural connection interpretation and detail binding.

This module builds a versioned, evidence-backed connection interpretation model
from the Sarsfield structural detail sheets S401 (page 12, revision E) and
S402 (page 13, revision B).  It does not measure, scale, invent or approve
engineering information.

Design rules enforced here and by the independent verifier:

* Every engineering field carries its own status:
  OBSERVED, NOT_OBSERVED, AMBIGUOUS, CONFLICTED, NOT_APPLICABLE,
  NOT_EXTRACTED.
* Every field carries evidence pointing at the 300 dpi source crop and the
  normalised source region.  A NOT_OBSERVED/AMBIGUOUS/CONFLICTED field still
  carries evidence — the absence or conflict is itself the observation.
* Observed geometry is separated from interpreted engineering meaning.
* Proximity never promotes to a binding.  Occurrence-level bindings are never
  confirmed by this module.
* The human review ledger is separate from the machine observations.  An empty
  ledger means PENDING_REVIEW, not approval.
* No physical dimension is derived from the drawing scale.  Only explicitly
  written dimensions and designations are recorded; units are recorded as
  written and are never assumed.
* No database, no deployment, no commit.
"""

from __future__ import annotations

import copy
import hashlib
import json
import re
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

SCHEMA = "steelspec-structural-connection-model-1"
VERSION = "1.0.0"
DECISION_SCHEMA = "steelspec-structural-connection-decisions-1"
DECISION_VERSION = "1.0.0"
DECISION_TYPES = (
    "DETAIL_INTERPRETATION",
    "DETAIL_TO_MEMBER_ASSOCIATION",
    "PLAN_CALLOUT_VERIFICATION",
)
DECISION_VALUES = ("CONFIRM", "CORRECT", "REJECT", "UNRESOLVED", "DEFER")
REVIEW_STATUSES = (
    "PENDING_REVIEW",
    "CONFIRMED",
    "CORRECTED",
    "REJECTED",
    "UNRESOLVED",
    "DEFERRED",
)
STATUSES = (
    "OBSERVED",
    "NOT_OBSERVED",
    "AMBIGUOUS",
    "CONFLICTED",
    "NOT_APPLICABLE",
    "NOT_EXTRACTED",
)
ASSOCIATION_STATUSES = (
    "MARK_LEVEL_SUPPORTED",
    "CANDIDATE_MARK_LEVEL",
    "SECTION_MATCH_ONLY",
    "PROXIMITY_ONLY_NO_BINDING",
    "UNRESOLVED",
    "REJECTED",
)
ASSOCIATION_BASES = (
    "EXPLICIT_MARK_IN_DETAIL",
    "EXPLICIT_ANNOTATION_REFERENCE",
    "EXPLICIT_CALLOUT_REFERENCE",
    "SECTION_MATCH_TO_SCHEDULE",
    "PLAN_MARK_ADJACENT_TO_CALLOUT",
    "INTERFACE_PROXIMITY_ONLY",
)
EXPLICIT_BINDING_EVIDENCE = (
    "EXPLICIT_MARK_IN_DETAIL",
    "EXPLICIT_ANNOTATION_REFERENCE",
    "EXPLICIT_CALLOUT_REFERENCE",
)
CONNECTION_TYPES = (
    "PLUG_WELDED_STARTER_BARS",
    "BOLTED_END_PLATE",
    "SCREWED_PLATE",
    "CAST_IN_BOLTED_BASE_PLATE",
    "BOLTED_CLEAT",
    "CHEMSET_ANCHORED_BASE_PLATE",
    "BOLTED_PLATE_TO_WALL",
    "WELDED_CAP_PLATE",
    "BOLTED_BALUSTRADE_BASE",
    "BOLTED_PLATE_AND_WELDED_ASSEMBLY",
    "BOLTED_TIMBER_PLATE",
    "WELDED_TOP_PLATE_WITH_COACH_SCREWS",
    "BOLTED_CLEAT_TO_TIMBER",
    "BOLTED_JOIST_HANGER",
    "WELDED_STUDS_TO_SLAB",
    "WELDED_BAR_ANCHOR",
    "BOLTED_WEB_CLEAT_WITH_CHEMSET_PLATE",
    "NOT_INTERPRETED",
)

# ---------------------------------------------------------------------------
# Source and input identities (verified by the build and the verifier)
# ---------------------------------------------------------------------------
SOURCE_FILE = Path(
    "/Users/chad/sarsfield-source/38958_60 Sarsfield Structural drawings.pdf")
EXPECTED_SOURCE_SHA256 = (
    "2c46c0da17574e788c0160e84085146f7312eaa4deb914fd2108a381a680deb7")
EXPECTED_SOURCE_SIZE = 11715155
EXPECTED_PAGE_COUNT = 13

M1_24_MODEL = Path("/tmp/m1_24/structural_spatial_model.json")
M1_25_MODEL = Path("/tmp/m1_25/reviewed_structural_model.json")
M1_23_SCHEDULE = Path("/tmp/m1_23/sarsfield_member_schedule.json")
EXPECTED_M1_24_FINGERPRINT = (
    "ef23b3c34fa8dbf2296b18406b3300346f1b878633e02f38922d94d4db638da5")
EXPECTED_M1_25_FINGERPRINT = (
    "130875ff96df72bab44d1442924734bd3f6bb7f53c87c5dbcc9e925298f2c5fd")

DETAIL_PAGES = {
    "S401": {"page": 12, "revision": "E",
             "render": "source_pages/page-12.png"},
    "S402": {"page": 13, "revision": "B",
             "render": "source_pages/page-13.png"},
}


# ---------------------------------------------------------------------------
# Field helpers
# ---------------------------------------------------------------------------
def _ev(detail_id: str, kind: str, text: str) -> dict:
    return {"kind": kind, "detail_id": detail_id, "text": text}


def O(detail_id: str, value: Any, text: str, note: str | None = None) -> dict:
    """An explicitly observed field."""
    return {"value": value, "status": "OBSERVED", "note": note,
            "evidence": [_ev(detail_id, "SOURCE_ANNOTATION_TEXT", text)]}


def NO(detail_id: str, what: str, note: str | None = None) -> dict:
    """A field that is absent from the source region."""
    return {"value": None, "status": "NOT_OBSERVED", "note": note,
            "evidence": [_ev(detail_id, "ABSENCE_OF_SOURCE_TEXT", what)]}


def AMB(detail_id: str, value: Any, text: str,
        note: str | None = None) -> dict:
    return {"value": value, "status": "AMBIGUOUS", "note": note,
            "evidence": [_ev(detail_id, "AMBIGUOUS_SOURCE_READING", text)]}


def CONF(detail_id: str, value: Any, text: str,
         note: str | None = None) -> dict:
    return {"value": value, "status": "CONFLICTED", "note": note,
            "evidence": [_ev(detail_id, "CONFLICTING_SOURCE_READING", text)]}


def NE(detail_id: str, what: str, note: str | None = None) -> dict:
    return {"value": None, "status": "NOT_EXTRACTED", "note": note,
            "evidence": [_ev(detail_id, "NOT_EXTRACTED", what)]}


def build_detail(spec: Mapping[str, Any]) -> dict:
    """Expand a compact detail specification into the full record."""
    did = spec["detail_id"]
    fields = {}
    for group in ("members", "marks", "sections", "plates", "cleats",
                  "end_plates", "gussets", "stiffeners", "bolts", "holes",
                  "welds", "anchors", "screws", "studs", "bars", "straps",
                  "washers", "dimensions", "notes"):
        fields[group] = spec.get(group, [])
    material_grade = spec.get(
        "material_grade",
        NO(did, "No material grade is written in the source detail/annotation "
                "region; only section designations are written."))
    hole_diameter = spec.get(
        "hole_diameter",
        NO(did, "No hole diameter is written in the source detail region; "
                "bolt designations do not state hole diameter."))
    connection_type = spec.get(
        "connection_type",
        {"value": "NOT_INTERPRETED", "status": "NOT_EXTRACTED",
         "note": "No explicit connection type is stated and no fastener type "
                 "is sufficient to name one.",
         "evidence": [_ev(did, "NOT_EXTRACTED",
                          "No explicit connection type annotation read.")]})
    structural_role = spec.get(
        "structural_role",
        {"value": None, "status": "AMBIGUOUS",
         "note": "The structural role is not stated; any role name would be "
                 "an interpretation.",
         "evidence": [_ev(did, "INTERPRETATION_NOT_SOURCE_TEXT",
                          "Drawn arrangement only; no role statement.")]})
    field_summary = defaultdict(int)
    for group in fields.values():
        for item in group:
            field_summary[item["status"]] += 1
    field_summary[material_grade["status"]] += 1
    field_summary[hole_diameter["status"]] += 1
    field_summary[connection_type["status"]] += 1
    field_summary[structural_role["status"]] += 1
    view_relationship = {
        "value": "SINGLE_DETAIL_VIEW_AT_1_10",
        "status": "AMBIGUOUS",
        "note": ("The title block prints DETAIL n at 1:10.  No "
                 "section/elevation/plan label is printed, so the view "
                 "type is not asserted."),
        "evidence": [_ev(did, "DRAWING_TITLE",
                         f"DETAIL {spec['detail_number']} / 1:10")],
    }
    field_summary[view_relationship["status"]] += 1
    record = {
        "detail_id": did,
        "detail_number": spec["detail_number"],
        "printed_bubble_sheet": spec["bubble_sheet"],
        "drawing_sheet": spec["sheet"],
        "drawing_revision": spec["revision"],
        "page": spec["page"],
        "scale_text": "1:10",
        "source_region_normalized_top_origin": spec["region"],
        "crop_file": f"detail_images/{did}.png",
        "crop_sha256": spec.get("crop_sha256"),
        "title_text": f"DETAIL {spec['detail_number']}",
        "referenced_by_m1_24_callouts": spec.get("callouts", []),
        "referenced_by_m1_26_additional_callouts":
            spec.get("additional_callouts", []),
        "observed_geometry": {
            "summary": spec["summary"],
            "member_lines": spec.get("member_lines", []),
            "sections_visible": [item["value"] for item in fields["sections"]
                                 if item["status"] == "OBSERVED"],
            "marks_visible": [item["value"] for item in fields["marks"]
                              if item["status"] == "OBSERVED"],
        },
        "view_relationship": view_relationship,
        "engineering_fields": fields,
        "material_grade": material_grade,
        "hole_diameter": hole_diameter,
        "connection_type": connection_type,
        "structural_role": structural_role,
        "interpretation_boundary": {
            "observed_geometry_status": "OBSERVED",
            "interpreted_meaning_status": "NOT_EXTRACTED",
            "note": ("Observed geometry and source annotations are recorded "
                     "separately from any engineering interpretation.  No "
                     "connection capacity, adequacy or design intent is "
                     "asserted."),
        },
        "field_status_summary": dict(field_summary),
        "provenance": {
            "observation_methods": [
                "300_DPI_SOURCE_CROP",
                "OPERATOR_ASSISTED_VISUAL_READ",
                "MACOS_VISION_OCR_FINDING_AID",
            ],
            "source_render": DETAIL_PAGES[spec["sheet"]]["render"],
            "source_region_normalized_top_origin": spec["region"],
            "review_required": True,
        },
        "review_status": "PENDING_REVIEW",
        "review_decision": None,
        "review_history": [],
        "original_machine_observation_preserved": True,
    }
    return record


# ---------------------------------------------------------------------------
# Detail evidence registry
# ---------------------------------------------------------------------------
def detail_specs() -> list[dict]:
    """The 21 steel details physically observed on S401 and S402.

    Values are transcribed from 300 dpi crops.  Text in quotes is exactly the
    source annotation text (abbreviations preserved).  Nothing is expanded or
    converted.
    """
    specs: list[dict] = []

    # ---------------- S401 (page 12, revision E) ----------------
    d = "S401-D20"
    specs.append({
        "detail_id": d, "detail_number": 20, "bubble_sheet": "S101",
        "sheet": "S401", "revision": "E", "page": 12,
        "region": {"x": 0.030, "y": 0.100, "w": 0.210, "h": 0.215},
        "summary": ("Section at a slab edge: a 250UC73 column (B15) with "
                    "D12 starter bars plug-welded to the flange, 10 mm "
                    "stiffeners at 600 CRS and a 100x10 EA fillet-welded all "
                    "round; SE62 mesh with 30 top cover in the slab."),
        "callouts": ["S101-DET-06", "S101-DET-09"],
        "marks": [O(d, "B15", "250UC73 (B15)")],
        "sections": [O(d, "250UC73", "250UC73 (B15)")],
        "plates": [AMB(d, "100x10 EA", "100x10 EA FWAR",
                       "EA is a source abbreviation and is not expanded.")],
        "stiffeners": [O(d, "10 STIFFENER - 600 CRS", "10 STIFFENER - 600 CRS")],
        "bolts": [],
        "welds": [O(d, "D12 STA PLUG WELD TO FLANGE",
                    "D12 STA - 400 CRS, PLUG WELD TO FLANGE D12 ALONG."),
                  AMB(d, "FWAR", "100x10 EA FWAR",
                      "FWAR is a source abbreviation; all-round extent is "
                      "stated as an abbreviation only.")],
        "dimensions": [O(d, "600", "600"), O(d, "75", "75"),
                       O(d, "58", "58")],
        "notes": [O(d, "SE62 MESH, 30 TOP CVR", "SE62 MESH, 30 TOP CVR")],
        "connection_type": {
            "value": "PLUG_WELDED_STARTER_BARS", "status": "OBSERVED",
            "evidence": [_ev(d, "EXPLICIT_FASTENER_TEXT",
                             "PLUG WELD TO FLANGE; D12 STA")],
            "note": "The fastener type is explicit; the structural role is "
                    "not."},
        "structural_role": {
            "value": "COLUMN_TO_SLAB_EDGE", "status": "AMBIGUOUS",
            "evidence": [_ev(d, "DRAWN_ARRANGEMENT",
                             "Column shown at slab edge with starter bars.")],
            "note": "Role inferred from the drawn arrangement; not stated."},
    })

    d = "S401-D21"
    specs.append({
        "detail_id": d, "detail_number": 21, "bubble_sheet": "S101",
        "sheet": "S401", "revision": "E", "page": 12,
        "region": {"x": 0.240, "y": 0.020, "w": 0.220, "h": 0.280},
        "summary": ("250PFC rafter meeting a vertical member at a solid pack, "
                    "with a 150x10 end plate and 2-M20 8.8/S bolts; 6 fillet "
                    "weld symbols; weatherboards refer arch."),
        "member_lines": ["250PFC diagonal member line",
                         "vertical member line (section not read)"],
        "callouts": ["S101-DET-01"],
        "sections": [O(d, "250PFC", "250PFC"),
                     NO(d, "The vertical member's section designation is cut "
                           "by the crop/leader in the source region.")],
        "end_plates": [O(d, "150x10 END PL", "150x10 END PL")],
        "bolts": [O(d, "2 - M20 8.8/S", "2 - M20 8.8/S BOLTS")],
        "welds": [O(d, "6", "6 (fillet weld symbol)")],
        "notes": [O(d, "SOLID PACK", "SOLID PACK"),
                  O(d, "WEATHERBOARDS REFER ARCH",
                    "WEATHERBOARDS REFER ARCH")],
        "connection_type": {
            "value": "BOLTED_END_PLATE", "status": "OBSERVED",
            "evidence": [_ev(d, "EXPLICIT_FASTENER_TEXT",
                             "150x10 END PL; 2 - M20 8.8/S BOLTS")]},
        "structural_role": {
            "value": "RAFTER_TO_VERTICAL_MEMBER", "status": "AMBIGUOUS",
            "evidence": [_ev(d, "DRAWN_ARRANGEMENT",
                             "Rafter meets a vertical member.")],
            "note": "Role inferred; the vertical member is not fully shown."},
    })

    d = "S401-D22"
    specs.append({
        "detail_id": d, "detail_number": 22, "bubble_sheet": "S101",
        "sheet": "S401", "revision": "E", "page": 12,
        "region": {"x": 0.545, "y": 0.050, "w": 0.155, "h": 0.250},
        "summary": ("250PFC with a 60x10 cap and a 200x80x8 plate fixed with "
                    "3 - 8G screws; 6 fillet weld symbols; 60x10 at 100 CRS."),
        "sections": [O(d, "250PFC", "250PFC")],
        "plates": [O(d, "200x80x8 PL", "200x80x8 PL"),
                   O(d, "60x10 CAP", "60x10 CAP")],
        "screws": [O(d, "3 - 8G SCREWS", "3 - 8G SCREWS.")],
        "welds": [O(d, "6", "6 (fillet weld symbol)")],
        "dimensions": [O(d, "100 CRS", "60x10 - 100 CRS")],
        "connection_type": {
            "value": "SCREWED_PLATE", "status": "OBSERVED",
            "evidence": [_ev(d, "EXPLICIT_FASTENER_TEXT",
                             "200x80x8 PL; 3 - 8G SCREWS")]},
        "structural_role": {
            "value": None, "status": "AMBIGUOUS",
            "evidence": [_ev(d, "DRAWN_ARRANGEMENT",
                             "PFC with plate and screws; support not shown.")],
            "note": "Support member and role are not stated."},
    })

    d = "S401-D23"
    specs.append({
        "detail_id": d, "detail_number": 23, "bubble_sheet": "S101",
        "sheet": "S401", "revision": "E", "page": 12,
        "region": {"x": 0.680, "y": 0.030, "w": 0.180, "h": 0.195},
        "summary": ("Concrete wall base plate: 90x10mm base plate on 30 "
                    "drypack, 2-M16 HD bolts x 300 LG cast 230 min into "
                    "concrete, 2-D12 U-bar x 600 LG leg; a HD bolt spacing "
                    "table gives A by PFC size."),
        "sections": [AMB(d, "PFC/UC", "PFCUC / PFC or UC (rotated text)",
                         "The section family is not unambiguously readable.")],
        "plates": [O(d, "90x10mm BASE PL", "90x10mm BASE PL")],
        "anchors": [O(d, "2-M16 H.D. BOLTS x 300 LG CAST 230 MIN INTO CONCRETE",
                      "2-M16 H.D. BOLTS x 300 LG CAST 230 MIN INTO CONCRETE"),
                    O(d, "2-D12 U-BAR x 600 LG LEG",
                      "2-D12 U-BAR x 600 LG LEG")],
        "dimensions": [O(d, "100 MIN", "100 MIN"),
                       O(d, "\"A\" (table)", "\"A\""),
                       O(d, "70 PROJECTION", "70 PROJECTION"),
                       O(d, "230 MIN", "230 MIN"),
                       O(d, "H.D. BOLT SPACING 150/180-200/230-250 -> "
                             "70/90/140",
                         "H.D. BOLT SPACING table: 150 -> 70; 180/200 -> 90; "
                         "230/250 -> 140")],
        "notes": [O(d, "30 DRYPACK", "30 DRYPACK"),
                  O(d, "T.O.WALL", "T.O.WALL"),
                  O(d, "EDGE OF CONC", "EDGE OF CONC")],
        "connection_type": {
            "value": "CAST_IN_BOLTED_BASE_PLATE", "status": "OBSERVED",
            "evidence": [_ev(d, "EXPLICIT_FASTENER_TEXT",
                             "90x10mm BASE PL; 2-M16 H.D. BOLTS x 300 LG")]},
        "structural_role": {
            "value": "POST_BASE_TO_CONCRETE_WALL", "status": "AMBIGUOUS",
            "evidence": [_ev(d, "DRAWN_ARRANGEMENT",
                             "Base plate on concrete wall.")],
            "note": "Role inferred; member family is ambiguous."},
    })

    d = "S401-D24"
    specs.append({
        "detail_id": d, "detail_number": 24, "bubble_sheet": "S101",
        "sheet": "S401", "revision": "E", "page": 12,
        "region": {"x": 0.020, "y": 0.250, "w": 0.230, "h": 0.180},
        "summary": ("190x45 SG8 timber joist (J2) with a 180x70x8 cleat at "
                    "600 CRS fixed by 2-M12 bolts; 6KN strap at 400 CRS; "
                    "60x6 at 100 CRS."),
        "callouts": ["S102-DET-07"],
        "marks": [O(d, "J2", "190x45 SG8 (J2)")],
        "sections": [O(d, "190x45 SG8 (J2)", "190x45 SG8 (J2)")],
        "cleats": [O(d, "180x70x8 CLEAT - 600 CRS",
                     "180x70x8 CLEAT - 600 CRS")],
        "plates": [O(d, "60x6 - 100 CRS", "60x6 - 100 CRS")],
        "bolts": [O(d, "2 - M12 BOLTS", "2 - M12 BOLTS")],
        "straps": [O(d, "6KN STRAP - 400 CRS", "6KN STRAP - 400 CRS")],
        "dimensions": [O(d, "100", "100"), O(d, "50", "50")],
        "connection_type": {
            "value": "BOLTED_CLEAT", "status": "OBSERVED",
            "evidence": [_ev(d, "EXPLICIT_FASTENER_TEXT",
                             "180x70x8 CLEAT; 2 - M12 BOLTS")]},
        "structural_role": {
            "value": "TIMBER_JOIST_TO_STEEL", "status": "AMBIGUOUS",
            "evidence": [_ev(d, "DRAWN_ARRANGEMENT",
                             "Timber member fixed to a cleat.")],
            "note": "The steel support member is not designated."},
    })

    d = "S401-D25"
    specs.append({
        "detail_id": d, "detail_number": 25, "bubble_sheet": "S101",
        "sheet": "S401", "revision": "E", "page": 12,
        "region": {"x": 0.240, "y": 0.240, "w": 0.160, "h": 0.190},
        "summary": ("89x6 SHS post base on concrete: 250x90x10 plate with "
                    "2-M20 8.8/S chemset anchors drilled 120 into concrete; "
                    "6 weld symbol."),
        "callouts": ["S101-DET-04"],
        "sections": [O(d, "89x6 SHS", "89x6 SHS")],
        "plates": [O(d, "250x90x10 PL", "250x90x10 PL")],
        "bolts": [O(d, "2 - M20 8.8/S CHEMSET",
                     "250x90x10 PL + 2 - M20 8.8/S CHEMSET, DRILL 120 INTO "
                     "CONC.")],
        "welds": [O(d, "6", "6 (fillet weld symbol)")],
        "dimensions": [O(d, "120", "120")],
        "connection_type": {
            "value": "CHEMSET_ANCHORED_BASE_PLATE", "status": "OBSERVED",
            "evidence": [_ev(d, "EXPLICIT_FASTENER_TEXT",
                             "250x90x10 PL + 2 - M20 8.8/S CHEMSET")]},
        "structural_role": {
            "value": "POST_BASE_TO_CONCRETE", "status": "AMBIGUOUS",
            "evidence": [_ev(d, "DRAWN_ARRANGEMENT",
                             "SHS post on concrete base.")],
            "note": "Role inferred from the drawn arrangement."},
    })

    d = "S401-D26"
    specs.append({
        "detail_id": d, "detail_number": 26, "bubble_sheet": "S101",
        "sheet": "S401", "revision": "E", "page": 12,
        "region": {"x": 0.370, "y": 0.220, "w": 0.320, "h": 0.250},
        "summary": ("250UC73 (B15) beam bolted through a 250x10 plate to a "
                    "masonry wall with 4 - M20 8.8/S bolts; 10mm stiffeners "
                    "B.S.; an 89x6 SHS below; 'REFER TABLE FOR BOLT SIZES' "
                    "and a detail 38 reference."),
        "member_lines": ["250UC73 horizontal member line",
                         "89x6 SHS vertical member line",
                         "masonry wall boundary"],
        "callouts": ["S101-DET-15"],
        "marks": [O(d, "B15", "250UC73 (B15)")],
        "sections": [O(d, "250UC73 (B15)", "250UC73 (B15)"),
                     O(d, "89x6 SHS", "89x6 SHS")],
        "plates": [O(d, "250x10 PL", "250x10 PL")],
        "bolts": [O(d, "4 - M20 8.8/S BOLTS", "4 - M20 8.8/S BOLTS")],
        "stiffeners": [AMB(d, "10mm STIFFENERS B.S.",
                           "10mm STIFFENERS B.S.",
                           "B.S. is a source abbreviation and is not "
                           "expanded.")],
        "dimensions": [O(d, "35", "35"), O(d, "10", "10"), O(d, "10", "10")],
        "notes": [O(d, "REFER TABLE FOR BOLT SIZES",
                    "REFER TABLE FOR BOLT SIZES"),
                  O(d, "MASONRY WALL", "MASONRY WALL")],
        "connection_type": {
            "value": "BOLTED_PLATE_TO_WALL", "status": "OBSERVED",
            "evidence": [_ev(d, "EXPLICIT_FASTENER_TEXT",
                             "250x10 PL; 4 - M20 8.8/S BOLTS")]},
        "structural_role": {
            "value": "BEAM_TO_MASONRY_WALL", "status": "AMBIGUOUS",
            "evidence": [_ev(d, "EXPLICIT_ANNOTATION",
                             "MASONRY WALL is written; beam/wall relation "
                             "is drawn.")],
            "note": "The wall relation is annotated; the member role is "
                    "still an interpretation."},
    })

    d = "S401-D28"
    specs.append({
        "detail_id": d, "detail_number": 28, "bubble_sheet": "S101",
        "sheet": "S401", "revision": "E", "page": 12,
        "region": {"x": 0.600, "y": 0.180, "w": 0.200, "h": 0.220},
        "summary": ("Base plate within a wall: 10mm base plate with 2-M12 "
                    "chemset anchors at 200mm minimum embedment, 70 min to "
                    "slab edge, 20 drypack mortar; 170 MIN, 35, 70; 6 weld."),
        "callouts": ["S101-DET-07"],
        "plates": [O(d, "10mm BASE PLATE", "10mm BASE PLATE")],
        "anchors": [O(d, "2-M12 CHEMSET ANCHORS, 200mm MIN EMBEDMENT",
                      "2-M12 CHEMSET ANCHORS, 200mm MIN EMBEDMENT")],
        "welds": [O(d, "6", "6 (fillet weld symbol)")],
        "dimensions": [O(d, "170 MIN", "170 MIN"), O(d, "35", "35"),
                       O(d, "70", "70"),
                       O(d, "70 MIN TO SLAB EDGE",
                         "(70min DIST. TO SLAB EDGE)")],
        "notes": [O(d, "20 DRYPACK MORTAR", "20 DRYPACK MORTAR"),
                  O(d, "ORIENTATE TO FIT WITHIN WALL",
                    "ORIENTATE TO FIT WITHIN WALL"),
                  O(d, "SLAB EDGE", "SLAB EDGE")],
        "connection_type": {
            "value": "CHEMSET_ANCHORED_BASE_PLATE", "status": "OBSERVED",
            "evidence": [_ev(d, "EXPLICIT_FASTENER_TEXT",
                             "10mm BASE PLATE; 2-M12 CHEMSET ANCHORS")]},
        "structural_role": {
            "value": None, "status": "AMBIGUOUS",
            "evidence": [_ev(d, "DRAWN_ARRANGEMENT",
                             "Base plate within wall; member not shown.")],
            "note": "The member above the base plate is cut off; role not "
                    "stated."},
    })

    d = "S401-D29"
    specs.append({
        "detail_id": d, "detail_number": 29, "bubble_sheet": "S102",
        "sheet": "S401", "revision": "E", "page": 12,
        "region": {"x": 0.020, "y": 0.300, "w": 0.340, "h": 0.255},
        "summary": ("Crossing of 2/190x45 (B1) members and a 200UB30 (B2) "
                    "beam with full-depth 6mm cleats and 2-M12 bolts at 60 "
                    "CRS; 6 weld symbols; 60 dimensions."),
        "member_lines": ["two 2/190x45 member lines",
                         "200UB30 horizontal member line"],
        "callouts": ["S102-DET-03", "S103-DET-02"],
        "marks": [O(d, "B1", "2/190x45 (B1)"),
                  O(d, "B2", "200UB30 (B2)")],
        "sections": [O(d, "2/190x45 (B1)", "2/190x45 (B1)"),
                     O(d, "200UB30 (B2)", "200UB30 (B2)")],
        "cleats": [O(d, "FULL DEPTH 6mm CLEATS", "FULL DEPTH 6mm CLEATS")],
        "bolts": [O(d, "2 - M12 BOLTS - 60 CRS", "2 - M12 BOLTS - 60 CRS")],
        "welds": [O(d, "6", "6 (fillet weld symbol)")],
        "dimensions": [O(d, "60", "60"), O(d, "60", "60"), O(d, "60", "60")],
        "connection_type": {
            "value": "BOLTED_CLEAT", "status": "OBSERVED",
            "evidence": [_ev(d, "EXPLICIT_FASTENER_TEXT",
                             "FULL DEPTH 6mm CLEATS + 2 - M12 BOLTS")]},
        "structural_role": {
            "value": "TIMBER_TO_STEEL_BEAM", "status": "AMBIGUOUS",
            "evidence": [_ev(d, "DRAWN_ARRANGEMENT",
                             "Timber members cross a steel beam.")],
            "note": "Role inferred from member designations and geometry."},
    })

    d = "S401-D30"
    specs.append({
        "detail_id": d, "detail_number": 30, "bubble_sheet": "S102",
        "sheet": "S401", "revision": "E", "page": 12,
        "region": {"x": 0.360, "y": 0.420, "w": 0.160, "h": 0.155},
        "summary": ("89x6 SHS (C1) post with a 10mm cap plate and 10mm "
                    "stiffener welded to a 250PFC and a 75x5 SHS; 6mm FWAR to "
                    "PFC; a detail 5 reference."),
        "callouts": ["S102-DET-02", "S102-DET-10", "S102-DET-11"],
        "marks": [O(d, "C1", "89x6 SHS (C1)")],
        "sections": [O(d, "89x6 SHS (C1)", "89x6 SHS (C1)"),
                     O(d, "250PFC", "250PFC"),
                     O(d, "75x5 SHS", "75x5 SHS")],
        "plates": [O(d, "10mm CAP PL", "10mm CAP PL")],
        "stiffeners": [O(d, "10mm STIFFENER", "10mm STIFFENER")],
        "welds": [O(d, "6mm FWAR TO PFC", "6mm FWAR TO PFC"),
                  O(d, "6", "6 (fillet weld symbol)")],
        "notes": [O(d, "detail 5 reference", "5 (detail reference bubble)")],
        "connection_type": {
            "value": "WELDED_CAP_PLATE", "status": "OBSERVED",
            "evidence": [_ev(d, "EXPLICIT_WELD_TEXT",
                             "10mm CAP PL; 6mm FWAR TO PFC")]},
        "structural_role": {
            "value": "POST_TO_PFC_BEAM", "status": "AMBIGUOUS",
            "evidence": [_ev(d, "DRAWN_ARRANGEMENT",
                             "SHS post capped and welded to a PFC.")],
            "note": "Role inferred from the drawn arrangement."},
    })

    d = "S401-D31"
    specs.append({
        "detail_id": d, "detail_number": 31, "bubble_sheet": "S102",
        "sheet": "S401", "revision": "E", "page": 12,
        "region": {"x": 0.335, "y": 0.435, "w": 0.145, "h": 0.290},
        "summary": ("Stair balustrade post base: 60x10 top, 60x6 at 100 CRS, "
                    "30, 90x10 plate, M12 bolts, 6KN strap at 600 CRS."),
        "callouts": ["S102-DET-04"],
        "title_note": "STAIR BALUSTRADE",
        "plates": [O(d, "90x10", "90x10"),
                   O(d, "60x10", "60x10"),
                   O(d, "60x6 - 100 CRS", "60x6 - 100 CRS")],
        "bolts": [O(d, "M12 BOLTS", "M12 BOLTS")],
        "straps": [O(d, "6KN STRAP - 600 CRS", "6KN STRAP - 600 CRS")],
        "dimensions": [O(d, "30", "30"), O(d, "100 CRS", "60x6 - 100 CRS")],
        "notes": [O(d, "STAIR BALUSTRADE", "STAIR BALUSTRADE")],
        "connection_type": {
            "value": "BOLTED_BALUSTRADE_BASE", "status": "OBSERVED",
            "evidence": [_ev(d, "EXPLICIT_FASTENER_TEXT",
                             "90x10 plate; M12 BOLTS; STAIR BALUSTRADE")]},
        "structural_role": {
            "value": "STAIR_BALUSTRADE_POST_BASE", "status": "OBSERVED",
            "evidence": [_ev(d, "EXPLICIT_TITLE", "STAIR BALUSTRADE")],
            "note": "The title names the assembly; no design adequacy is "
                    "asserted."},
    })

    d = "S401-D32"
    specs.append({
        "detail_id": d, "detail_number": 32, "bubble_sheet": "S102",
        "sheet": "S401", "revision": "E", "page": 12,
        "region": {"x": 0.500, "y": 0.400, "w": 0.220, "h": 0.325},
        "summary": ("200UB30 diagonal member with a 150x80x6 cleat and "
                    "2 - M20 8.8/S bolts to a 200PFC; 6 web stiffener at 2.5m "
                    "max CRS; 6 weld."),
        "member_lines": ["200UB30 diagonal member line",
                         "200PFC vertical member line"],
        "callouts": ["S102-DET-04"],
        "sections": [O(d, "200UB30", "200UB30"),
                     O(d, "200PFC", "200PFC")],
        "cleats": [O(d, "150x80x6 CLEAT", "150x80x6 CLEAT")],
        "bolts": [O(d, "2 - M20 8.8/S BOLTS", "2 - M20 8.8/S BOLTS")],
        "stiffeners": [O(d, "6 WEB STIFFENER AT 2.5m MAX CRS",
                         "6 WEB STIFFENER AT 2.5m MAX CRS")],
        "welds": [O(d, "6", "6 (fillet weld symbol)")],
        "connection_type": {
            "value": "BOLTED_CLEAT", "status": "OBSERVED",
            "evidence": [_ev(d, "EXPLICIT_FASTENER_TEXT",
                             "150x80x6 CLEAT; 2 - M20 8.8/S BOLTS")]},
        "structural_role": {
            "value": "DIAGONAL_MEMBER_TO_PFC", "status": "AMBIGUOUS",
            "evidence": [_ev(d, "DRAWN_ARRANGEMENT",
                             "Diagonal UB shown cleated to a PFC.")],
            "note": "Role inferred from geometry; not stated."},
    })

    d = "S401-D33"
    specs.append({
        "detail_id": d, "detail_number": 33, "bubble_sheet": "S102",
        "sheet": "S401", "revision": "E", "page": 12,
        "region": {"x": 0.600, "y": 0.450, "w": 0.280, "h": 0.275},
        "summary": ("Portal beam/column with a cleat to the B1 roof beam; a "
                    "45mm timber plate bolted to the top and sides of the "
                    "portal with M12-800 bolts and 50x50x3mm washers; "
                    "thickness to match portal flange end cap and stiffener "
                    "plate; min 2-90x45 timber studs full height; 6 fillet "
                    "welds; note that any splice to bracing portal beam must "
                    "be agreed with the engineer before fabrication."),
        "callouts": ["S102-DET-09"],
        "marks": [O(d, "B1", "CLEAT TO B1 ROOF BEAM")],
        "sections": [AMB(d, "PFC/UC", "PFC/UC",
                         "The section family is written as an alternative.")],
        "plates": [O(d, "45mm TIMBER PLATE", "45mm TIMBER PLATE"),
                   O(d, "PORTAL FLANGE END CAP",
                     "THICKNESS TO MATCH PORTAL FLANGE END CAP AND STIFFENER "
                     "PLATE"),
                   AMB(d, "THICKNESS TO MATCH", "THICKNESS TO MATCH",
                       "No numeric thickness is given for the matched plate.")],
        "bolts": [O(d, "M12-800 BOLTS", "M12-800 BOLTS")],
        "washers": [O(d, "50x50x3mm WASHERS", "50x50x3mm WASHERS")],
        "welds": [O(d, "6 FILLET WELDS", "6 (fillet weld symbols)")],
        "dimensions": [O(d, "50", "50"), O(d, "50", "50")],
        "notes": [O(d, "MIN 2-90x45 TIMBER STUDS FULL HEIGHT",
                    "MIN 2-90x45 TIMBER STUDS FULL HEIGHT"),
                  O(d, "SPLICE TO BE AGREED WITH ENGINEER BEFORE FABRICATION",
                    "NOTE: ANY SPLICE TO BRACING PORTAL BEAM TO BE AGREED "
                    "WITH ENGINEER BEFORE FABRICATION.")],
        "connection_type": {
            "value": "BOLTED_TIMBER_PLATE", "status": "OBSERVED",
            "evidence": [_ev(d, "EXPLICIT_FASTENER_TEXT",
                             "45mm TIMBER PLATE; M12-800 BOLTS")]},
        "structural_role": {
            "value": "PORTAL_TO_TIMBER_FRAMING", "status": "AMBIGUOUS",
            "evidence": [_ev(d, "EXPLICIT_ANNOTATION",
                             "CLEAT TO B1 ROOF BEAM; portal flange")],
            "note": "The B1 cleat is explicit; the overall portal role is an "
                    "interpretation."},
    })

    d = "S401-D34"
    specs.append({
        "detail_id": d, "detail_number": 34, "bubble_sheet": "S102",
        "sheet": "S401", "revision": "E", "page": 12,
        "region": {"x": 0.025, "y": 0.715, "w": 0.150, "h": 0.235},
        "summary": ("PFC beam with a 10mm end plate and 2 - M16 8.8/S bolts "
                    "to an SHS post; 35/75/35; 6 weld."),
        "callouts": ["S102-DET-06"],
        "sections": [NE(d, "PFC BEAM AS SPECIFIED is written; no specific "
                          "section designation is given."),
                     NE(d, "SHS POST AS SPECIFIED is written; no specific "
                          "section designation is given.")],
        "end_plates": [O(d, "10mm END PLATE", "10mm END PLATE")],
        "bolts": [O(d, "2 - M16 8.8/S BOLTS", "2 - M16 8.8/S BOLTS")],
        "welds": [O(d, "6", "6 (fillet weld symbol)")],
        "dimensions": [O(d, "35", "35"), O(d, "75", "75"), O(d, "35", "35")],
        "connection_type": {
            "value": "BOLTED_END_PLATE", "status": "OBSERVED",
            "evidence": [_ev(d, "EXPLICIT_FASTENER_TEXT",
                             "10mm END PLATE; 2 - M16 8.8/S BOLTS")]},
        "structural_role": {
            "value": "BEAM_TO_POST", "status": "AMBIGUOUS",
            "evidence": [_ev(d, "DRAWN_ARRANGEMENT",
                             "PFC end plate bolted to an SHS post.")],
            "note": "Section designations are 'as specified'; role is "
                    "inferred."},
    })

    d = "S401-D35"
    specs.append({
        "detail_id": d, "detail_number": 35, "bubble_sheet": "S102",
        "sheet": "S401", "revision": "E", "page": 12,
        "region": {"x": 0.120, "y": 0.695, "w": 0.190, "h": 0.255},
        "summary": ("UB/PFC beam seated on the top plate of wall framing; "
                    "6KN strap wrapped over the top plate for roof beams "
                    "only; cut back web, bend flange and rewelded with "
                    "continuous 6mm fillet weld all round; 2-M12 coach screws "
                    "at gauge, min 60mm long; 3/90x45 studs or beam spiked "
                    "together."),
        "callouts": ["S102-DET-05", "S103-DET-01"],
        "sections": [NE(d, "UB/PFC BEAM AS SPECIFIED is written; no specific "
                          "section designation is given.")],
        "plates": [O(d, "TOP PLATE", "TOP PLATE")],
        "screws": [O(d, "2-M12 COACH SCREWS", "2-M12 COACH SCREWS AT GAUGE TO "
                                              "SUIT BEAM MIN 60mm LONG")],
        "straps": [O(d, "6KN STRAP", "6KN STRAP WRAPPED OVER TOP PLATE FOR "
                                     "ROOF BEAMS ONLY")],
        "welds": [O(d, "CONTINUOUS 6mm FILLET WELD ALL ROUND",
                    "REWELD WITH CONTINUOUS 6mm FILLET WELD ALL ROUND")],
        "dimensions": [O(d, "60mm MIN", "MIN 60mm LONG")],
        "notes": [O(d, "FOR ROOF BEAMS ONLY", "FOR ROOF BEAMS ONLY"),
                  O(d, "3/90x45 STUDS OR BEAM (SPIKE POSTS TOGETHER)",
                    "3/90x45 STUDS OR BEAM (SPIKE POSTS TOGETHER)")],
        "connection_type": {
            "value": "WELDED_TOP_PLATE_WITH_COACH_SCREWS", "status": "OBSERVED",
            "evidence": [_ev(d, "EXPLICIT_FASTENER_TEXT",
                             "TOP PLATE; 2-M12 COACH SCREWS; CONTINUOUS 6mm "
                             "FILLET WELD")]},
        "structural_role": {
            "value": "BEAM_TO_WALL_FRAMING", "status": "AMBIGUOUS",
            "evidence": [_ev(d, "EXPLICIT_ANNOTATION",
                             "SEATED ON TOP PLATE OF WALL FRAMING")],
            "note": "The wall-framing relation is explicit; the beam role is "
                    "not."},
    })

    d = "S401-D36"
    specs.append({
        "detail_id": d, "detail_number": 36, "bubble_sheet": "S102",
        "sheet": "S401", "revision": "E", "page": 12,
        "region": {"x": 0.245, "y": 0.695, "w": 0.230, "h": 0.255},
        "summary": ("90x45 top plate with M12 4.6/S bolts at 800 CRS; "
                    "80x60mm cleat with 2-M12 bolts and 50x50x3mm washers; "
                    "2-90x45 timber studs bearing hard on the underside of the "
                    "bottom flange; 90x45 doubling stud; 30/60/60; 6 weld."),
        "callouts": ["S102-DET-01"],
        "sections": [NE(d, "UB/PFC BEAM AS SPECIFIED is written; no specific "
                          "section designation is given.")],
        "plates": [O(d, "90x45 TOP PLATE", "90x45 TOP PLATE M12"),
                   O(d, "80x60mm CLEAT", "80x60mm CLEAT")],
        "bolts": [O(d, "M12", "90x45 TOP PLATE M12"),
                  O(d, "4.6/S BOLTS AT 800 CRS",
                    "4.6/S BOLTS AT 800 CRS"),
                  O(d, "2-M12 BOLTS", "2-M12 BOLTS")],
        "washers": [O(d, "50x50x3mm WASHERS", "50x50x3mm WASHERS")],
        "welds": [O(d, "6", "6 (fillet weld symbol)")],
        "dimensions": [O(d, "30", "30"), O(d, "60", "60"), O(d, "60", "60"),
                       O(d, "800 CRS", "AT 800 CRS")],
        "notes": [O(d, "2-90x45 TIMBER STUDS TO BEAR HARD ON U/S OF BOTTOM "
                       "FLANGE",
                    "2-90x45 TIMBER STUDS TO BEAR HARD ON U/S OF BOTTOM "
                    "FLANGE"),
                  O(d, "90x45 DOUBLING STUD WELL SPIKED",
                    "90x45 DOUBLING STUD WELL SPIKED")],
        "connection_type": {
            "value": "BOLTED_CLEAT_TO_TIMBER", "status": "OBSERVED",
            "evidence": [_ev(d, "EXPLICIT_FASTENER_TEXT",
                             "80x60mm CLEAT; 2-M12 BOLTS; M12 4.6/S BOLTS")]},
        "structural_role": {
            "value": "BEAM_TO_TIMBER_STUD_WALL", "status": "AMBIGUOUS",
            "evidence": [_ev(d, "DRAWN_ARRANGEMENT",
                             "Beam cleated to timber studs.")],
            "note": "Role inferred from the drawn arrangement."},
    })

    d = "S401-D37"
    specs.append({
        "detail_id": d, "detail_number": 37, "bubble_sheet": "S102",
        "sheet": "S401", "revision": "E", "page": 12,
        "region": {"x": 0.415, "y": 0.680, "w": 0.185, "h": 0.270},
        "summary": ("Joist to UB beam: M12 4.6/S bolts at 800 CRS; 10 min; a "
                    "45, 70 or 2x45 timber plate to suit flange width, bearing "
                    "hard on the bottom flange; joist hanger to suit joist, "
                    "all holes filled (JH95x165 to double joist); 6 weld."),
        "callouts": ["S102-DET-08"],
        "sections": [NE(d, "JOIST AS SPECIFIED is written; no specific section "
                          "designation is given."),
                     NE(d, "UB BEAM AS SPECIFIED is written; no specific "
                          "section designation is given.")],
        "plates": [O(d, "45, 70 OR 2x45 TIMBER PLATE",
                     "45, 70 OR 2x45 TIMBER PLATE TO SUIT FLANGE WIDTH. "
                     "PLATE TO BEAR HARD ON BOTTOM FLANGE")],
        "bolts": [O(d, "M12 4.6/S BOLTS AT 800 CRS",
                     "M12 4.6/S BOLTS AT 800 CRS")],
        "welds": [O(d, "6", "6 (fillet weld symbol)")],
        "dimensions": [O(d, "10 MIN", "10 MIN"), O(d, "800 CRS", "AT 800 CRS")],
        "notes": [O(d, "JOIST HANGER TO SUIT JOIST",
                    "JOIST HANGER TO SUIT JOIST ALL HOLES FILLED (JH95x165 TO "
                    "DOUBLE JOIST)")],
        "connection_type": {
            "value": "BOLTED_JOIST_HANGER", "status": "OBSERVED",
            "evidence": [_ev(d, "EXPLICIT_FASTENER_TEXT",
                             "M12 4.6/S BOLTS; JOIST HANGER TO SUIT JOIST")]},
        "structural_role": {
            "value": "JOIST_TO_BEAM", "status": "OBSERVED",
            "evidence": [_ev(d, "EXPLICIT_ANNOTATION", "JOIST HANGER TO SUIT "
                                                      "JOIST")],
            "note": "The joist/beam relation is annotated; no adequacy is "
                    "asserted."},
    })

    d = "S401-D38"
    specs.append({
        "detail_id": d, "detail_number": 38, "bubble_sheet": "S101",
        "sheet": "S401", "revision": "E", "page": 12,
        "region": {"x": 0.580, "y": 0.480, "w": 0.260, "h": 0.470},
        "summary": ("Beam/column/bracing node at grid J: 250UC73 (B15) beam "
                    "and column; 250x10 plate with 4 - M20 8.8/S bolts; 10mm "
                    "stiffener plate each side; 250x240x10 end plate 6 FWAR; "
                    "250 SHS; B17; B16; 75x5 SHS with 6 FWAR; 60x8 steel flat "
                    "bar balustrade at 100 CRS; 60x10 capping; detail 26 "
                    "reference."),
        "member_lines": ["250UC73 horizontal member line",
                         "250UC73 vertical member line",
                         "250 SHS diagonal member line",
                         "75x5 SHS horizontal member line"],
        "callouts": ["S101-DET-02"],
        "marks": [O(d, "B15", "B15 250UC73"),
                  O(d, "B16", "B16"),
                  O(d, "B17", "B17")],
        "sections": [O(d, "250UC73 (B15)", "B15 250UC73"),
                     O(d, "250 SHS", "250 SHS"),
                     O(d, "75x5 SHS", "75x5 SHS"),
                     O(d, "60x8 STEEL FLAT BAR", "60x8 STEEL FLAT BAR"),
                     O(d, "60x10 CAPPING", "60x10 CAPPING")],
        "plates": [O(d, "250x10 PL", "250x10 PL"),
                   O(d, "250x240x10 PL END PLATE", "250x240x10PL. END PLATE")],
        "bolts": [O(d, "4 - M20 8.8/S BOLTS", "4 - M20 8.8/S BOLTS")],
        "stiffeners": [O(d, "10mm STIFFENER PL EACH SIDE",
                         "10mm STIFFENER PL EACH SIDE")],
        "welds": [O(d, "6 FWAR", "6 FWAR."), O(d, "6", "6 (fillet weld symbol)")],
        "dimensions": [O(d, "100 CRS", "BALUSTRADE AT 100 CRS")],
        "notes": [O(d, "grid J", "J (grid bubble)"),
                  O(d, "detail 26 reference", "26 (detail reference bubble)")],
        "connection_type": {
            "value": "BOLTED_PLATE_AND_WELDED_ASSEMBLY", "status": "OBSERVED",
            "evidence": [_ev(d, "EXPLICIT_FASTENER_TEXT",
                             "250x10 PL; 4 - M20 8.8/S BOLTS; 6 FWAR; 10mm "
                             "STIFFENER PL")]},
        "structural_role": {
            "value": "BEAM_COLUMN_BRACE_NODE", "status": "AMBIGUOUS",
            "evidence": [_ev(d, "DRAWN_ARRANGEMENT",
                             "Beam, column, bracing and balustrade meet at "
                             "grid J.")],
            "note": "The node arrangement is drawn; the engineering role is "
                    "an interpretation."},
    })

    # ---------------- S402 (page 13, revision B) ----------------
    d = "S402-D39"
    specs.append({
        "detail_id": d, "detail_number": 39, "bubble_sheet": "S101",
        "sheet": "S402", "revision": "B", "page": 13,
        "region": {"x": 0.010, "y": 0.010, "w": 0.270, "h": 0.310},
        "summary": ("150UB18 beam at a slab edge with 190x80 Nelson studs and "
                    "600 LG D12 hairpins at 300 CRS; 10 stiffener at 600 CRS "
                    "plus 100x10 EA; 600/100/25/125 dimensions."),
        "callouts": ["S101-DET-19"],
        "sections": [O(d, "150UB18", "150UB18")],
        "studs": [O(d, "190x80 NELSON STUDS + 600 LG D12 HAIRPINS - 300 CRS",
                    "190x80 NELSON STUDS + 600 LG D12 HAIRPINS - 300 CRS")],
        "plates": [AMB(d, "100x10 EA", "10 STIFFENER - 600 CRS + 100x10 EA",
                       "EA is a source abbreviation and is not expanded.")],
        "stiffeners": [O(d, "10 STIFFENER - 600 CRS",
                         "10 STIFFENER - 600 CRS")],
        "dimensions": [O(d, "600", "600"), O(d, "100", "100"),
                       O(d, "25", "25"), O(d, "125", "125")],
        "notes": [O(d, "SLAB EDGE", "SLAB EDGE")],
        "connection_type": {
            "value": "WELDED_STUDS_TO_SLAB", "status": "OBSERVED",
            "evidence": [_ev(d, "EXPLICIT_FASTENER_TEXT",
                             "190x80 NELSON STUDS; D12 HAIRPINS")]},
        "structural_role": {
            "value": "BEAM_TO_CONCRETE_SLAB", "status": "AMBIGUOUS",
            "evidence": [_ev(d, "DRAWN_ARRANGEMENT",
                             "Beam at slab edge with studs.")],
            "note": "Role inferred; composite design intent is not stated."},
    })

    d = "S402-D40"
    specs.append({
        "detail_id": d, "detail_number": 40, "bubble_sheet": "S101",
        "sheet": "S402", "revision": "B", "page": 13,
        "region": {"x": 0.240, "y": 0.010, "w": 0.280, "h": 0.310},
        "summary": ("Slope ribs to achieve min 100 topping under rebate; "
                    "175 MAX, 70 MAX; D12 along; 6 weld."),
        "callouts": ["S101-DET-10"],
        "bars": [O(d, "D12 ALONG", "D12 ALONG")],
        "welds": [O(d, "6", "6 (fillet weld symbol)")],
        "dimensions": [O(d, "MIN 100", "MIN 100 TOPPING UNDER REBATE"),
                       O(d, "175 MAX", "175 MAX"), O(d, "70 MAX", "70 MAX")],
        "notes": [O(d, "SLOPE RIBS TO ACHIEVE MIN 100 TOPPING UNDER REBATE",
                    "SLOPE RIBS TO ACHIEVE MIN 100 TOPPING UNDER REBATE.")],
        "connection_type": {
            "value": "WELDED_BAR_ANCHOR", "status": "AMBIGUOUS",
            "evidence": [_ev(d, "EXPLICIT_WELD_TEXT", "6 weld symbol"),
                         _ev(d, "EXPLICIT_BAR_TEXT", "D12 ALONG")],
            "note": "A weld symbol and a bar are visible, but the connected "
                    "parts are not explicitly named."},
        "structural_role": {
            "value": None, "status": "AMBIGUOUS",
            "evidence": [_ev(d, "DRAWN_ARRANGEMENT",
                             "Rib/bar detail at a rebate; not a named "
                             "structural connection.")],
            "note": "No member designation or role is stated."},
    })

    d = "S402-D41"
    specs.append({
        "detail_id": d, "detail_number": 41, "bubble_sheet": "S101",
        "sheet": "S402", "revision": "B", "page": 13,
        "region": {"x": 0.470, "y": 0.010, "w": 0.210, "h": 0.310},
        "summary": ("10mm web cleat with 2 - M16 8.8/S bolts to a 10mm plate "
                    "fixed with 4 - M16 chemsets; 170/150/30/40/170/40; 6 "
                    "weld."),
        "additional_callouts": ["S101-ADD-01"],
        "plates": [O(d, "10mm WEB CLEAT", "10mm WEB CLEAT + 2 - M16 8.8/S "
                                          "BOLTS"),
                   O(d, "10mm PL", "10mm PL + 4 - M16 CHEMSETS")],
        "bolts": [O(d, "2 - M16 8.8/S BOLTS", "2 - M16 8.8/S BOLTS"),
                  O(d, "4 - M16 CHEMSETS", "4 - M16 CHEMSETS")],
        "welds": [O(d, "6", "6 (fillet weld symbol)")],
        "dimensions": [O(d, "170", "170"), O(d, "150", "150"),
                       O(d, "30", "30"), O(d, "40", "40"),
                       O(d, "170", "170"), O(d, "40", "40")],
        "connection_type": {
            "value": "BOLTED_WEB_CLEAT_WITH_CHEMSET_PLATE", "status": "OBSERVED",
            "evidence": [_ev(d, "EXPLICIT_FASTENER_TEXT",
                             "10mm WEB CLEAT; 2 - M16 8.8/S BOLTS; 10mm PL; "
                             "4 - M16 CHEMSETS")]},
        "structural_role": {
            "value": None, "status": "AMBIGUOUS",
            "evidence": [_ev(d, "DRAWN_ARRANGEMENT",
                             "Cleat and plate; supported member not shown.")],
            "note": "The supported member is not designated."},
    })
    return specs


# ---------------------------------------------------------------------------
# Plan callout verification
# ---------------------------------------------------------------------------
def plan_callout_verification() -> list[dict]:
    """Re-read of the 24 M1.24 steel callouts plus two additional callouts.

    The M1.24 OCR string is preserved verbatim.  The M1.26 re-read is from a
    high-resolution crop of the same plan position.  Disagreements are not
    silently resolved.
    """
    rows = [
        # id, m1_24_ref, sheet, reread_num, reread_sheet, agreement, target,
        # note
        ("S101-DET-01", "21/S401", "S101", 21, "S401", "AGREE", "S401-D21",
         "OCR and crop agree."),
        ("S101-DET-02", "38/S401", "S101", 38, "S401", "AGREE", "S401-D38",
         "OCR and crop agree."),
        ("S101-DET-04", "25/S401", "S101", 25, "S401", "AGREE", "S401-D25",
         "OCR and crop agree."),
        ("S101-DET-06", "15/S401", "S101", 20, "S401", "NUMBER_DISAGREES",
         "S401-D20",
         "High-resolution crop and Vision OCR both read 20/S401.  S401 has no "
         "detail 15; detail 15 exists on S302 as a concrete detail.  M1.24 "
         "'15' is a misread and is not promoted."),
        ("S101-DET-07", "28/S401", "S101", 28, "S401", "AGREE", "S401-D28",
         "OCR and crop agree."),
        ("S101-DET-09", "20/S401", "S101", 20, "S401", "AGREE", "S401-D20",
         "OCR and crop agree."),
        ("S101-DET-10", "40/S402", "S101", 40, "S402", "AGREE", "S402-D40",
         "OCR and crop agree."),
        ("S101-DET-12", "23/S401", "S101", 23, "S401", "AGREE", "S401-D23",
         "OCR and crop agree."),
        ("S101-DET-15", "26/S401", "S101", 26, "S401", "AGREE", "S401-D26",
         "OCR and crop agree."),
        ("S101-DET-19", "39/S402", "S101", 39, "S402", "AGREE", "S402-D39",
         "OCR and crop agree; adjacent plan text reads B14 (STRINGER)."),
        ("S101-DET-22", "3/S402", "S101", 39, "S402", "NUMBER_DISAGREES",
         "S402-D39",
         "The exact M1.24 box contains the 39/S402 symbol with the number "
         "partially clipped; the crop and OCR read the sheet as S402 and the "
         "number as most consistent with 39.  This row is treated as a "
         "duplicate observation of S101-DET-19.  S402 has no detail 3, so "
         "'3/S402' is not a valid reference."),
        ("S102-DET-01", "36/S401", "S102", 36, "S401", "AGREE", "S401-D36",
         "OCR and crop agree."),
        ("S102-DET-02", "30/S401", "S102", 30, "S401", "AGREE", "S401-D30",
         "OCR and crop agree."),
        ("S102-DET-03", "29/S401", "S102", 29, "S401", "AGREE", "S401-D29",
         "OCR and crop agree."),
        ("S102-DET-04", "32/S401", "S102", 32, "S401", "AGREE", "S401-D32",
         "OCR and crop agree; a SIM note is adjacent."),
        ("S102-DET-05", "35/S401", "S102", 35, "S401", "AGREE", "S401-D35",
         "OCR and crop agree."),
        ("S102-DET-06", "34/S401", "S102", 34, "S401", "AGREE", "S401-D34",
         "OCR and crop agree."),
        ("S102-DET-07", "24/S401", "S102", 24, "S401", "AGREE", "S401-D24",
         "Crop reads 24/S401; Vision OCR returned the sheet only.  The number "
         "is confirmed visually."),
        ("S102-DET-08", "37/S401", "S102", 37, "S401", "AGREE", "S401-D37",
         "Crop reads 37/S401; Vision OCR returned the sheet only.  The number "
         "is confirmed visually."),
        ("S102-DET-09", "3/S401", "S102", 33, "S401", "NUMBER_DISAGREES",
         "S401-D33",
         "High-resolution crop and Vision OCR read 33/S401.  S401 has no "
         "detail 3."),
        ("S102-DET-10", "3/S401", "S102", 30, "S401", "NUMBER_DISAGREES",
         "S401-D30",
         "High-resolution crop and Vision OCR read 30/S401.  S401 has no "
         "detail 3."),
        ("S102-DET-11", "38/S401", "S102", 30, "S401", "NUMBER_DISAGREES",
         "S401-D30",
         "High-resolution crop and Vision OCR read 30/S401; the adjacent "
         "member label is B8.  This is not the same callout as S101-DET-02."),
        ("S103-DET-01", "35/S401", "S103", 35, "S401", "AGREE", "S401-D35",
         "OCR and crop agree."),
        ("S103-DET-02", "29/S401", "S103", 29, "S401", "AGREE", "S401-D29",
         "OCR and crop agree."),
    ]
    records = []
    for index, (cid, mref, plan_sheet, num, sheet, agreement, target,
                note) in enumerate(rows, 1):
        m24 = _m1_24_callout(cid)
        records.append({
            "verification_id": f"PCV-{index:03d}",
            "m1_24_callout_id": cid,
            "source_plan_sheet": plan_sheet,
            "source_page": m24.get("page"),
            "source_region_normalized_top_origin":
                m24.get("bbox_normalized_top_origin"),
            "m1_24_reference": mref,
            "m1_24_number": m24.get("number"),
            "m1_24_sheet_reference": m24.get("sheet_reference"),
            "m1_26_reread": {
                "number": num,
                "sheet": sheet,
                "reference": f"{num}/{sheet}",
                "method": "HIGH_RES_CROP_VISUAL_READ_WITH_VISION_OCR_FINDING_"
                          "AID",
                "crop_file": f"plan_callouts/{cid}.png",
                "ocr_texts": _ocr_texts(cid),
            },
            "agreement": agreement,
            "verified_target_detail_id": target,
            "target_exists_on_named_sheet": True,
            "resolution_status": (
                "DUPLICATE_OBSERVATION_NOT_A_BINDING"
                if cid == "S101-DET-22" else
                "RESOLVED_EXACT" if agreement == "AGREE"
                else "RESOLVED_CORRECTED_READING"),
            "promotion": {
                "promoted_from_m1_24": False,
                "note": ("M1.24 observation is preserved and not edited.  "
                         "Only the M1.26 re-read is used for M1.26 binding "
                         "evidence, and it remains review-required."),
            },
            "note": note,
            "review_status": "PENDING_REVIEW",
            "review_decision": None,
        })
    additional = [
        ("S101-ADD-01", "41/S402", "S101", 41, "S402", "S402-D41",
         {"x": 0.548, "y": 0.360, "w": 0.045, "h": 0.030},
         "41/S402 observed on S101 near F31 and the B14 (STRINGER) label.  It "
         "is absent from the M1.24 callout extraction.  Vision OCR misread "
         "the number as 'FS17' in this crop; 41 is confirmed visually and the "
         "sheet S402 is clear.  The region is approximate, taken from the "
         "high-resolution crop."),
        ("S101-ADD-02", "34/S401", "S101", 34, "S401", "S401-D34",
         {"x": 0.530, "y": 0.395, "w": 0.045, "h": 0.030},
         "34/S401 observed on S101 immediately below the 39/S402 symbol.  It "
         "is absent from the M1.24 callout extraction.  Vision OCR read '34' "
         "and 'S401' in this crop, corroborating the visual read.  The region "
         "is approximate, taken from the high-resolution crop."),
    ]
    for index, (cid, ref, plan_sheet, num, sheet, target, region,
                note) in enumerate(additional, len(rows) + 1):
        records.append({
            "verification_id": f"PCV-{index:03d}",
            "m1_24_callout_id": None,
            "source_plan_sheet": plan_sheet,
            "source_page": 4,
            "source_region_normalized_top_origin": region,
            "coordinate_basis": "APPROXIMATE_FROM_HIGH_RES_CROP",
            "m1_24_reference": None,
            "m1_24_number": None,
            "m1_24_sheet_reference": None,
            "m1_26_reread": {
                "number": num,
                "sheet": sheet,
                "reference": ref,
                "method": "HIGH_RES_CROP_VISUAL_READ_WITH_VISION_OCR_FINDING_"
                          "AID",
                "crop_file": f"plan_callouts/{cid}.png",
                "ocr_texts": _additional_ocr(cid),
            },
            "agreement": "ADDITIONAL_OBSERVATION_NOT_IN_M1_24",
            "verified_target_detail_id": target,
            "target_exists_on_named_sheet": True,
            "resolution_status": "ADDITIONAL_OBSERVATION",
            "promotion": {
                "promoted_from_m1_24": False,
                "note": "New M1.26 observation; not present in M1.24.",
            },
            "note": note,
            "review_status": "PENDING_REVIEW",
            "review_decision": None,
        })
    return records


def _m1_24_callout(callout_id: str) -> dict:
    try:
        model = json.loads(M1_24_MODEL.read_text(encoding="utf-8"))
        for item in model.get("detail_callouts", []):
            if item.get("detail_callout_id") == callout_id:
                return item
    except (OSError, json.JSONDecodeError):
        pass
    return {}


def _ocr_texts(callout_id: str) -> list[str]:
    path = Path("/tmp/m1_26_work/plan_callouts") / f"{callout_id}.png.ocr.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return [item["text"] for item in data.get("observations", [])]
    except (OSError, json.JSONDecodeError):
        return []


def _additional_ocr(callout_id: str) -> list[str]:
    for base in (Path("/tmp/m1_26/plan_callouts"),
                 Path("/tmp/m1_26_work/plan_callouts")):
        path = base / f"{callout_id}.png.ocr.json"
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            return [item["text"] for item in data.get("observations", [])]
        except (OSError, json.JSONDecodeError):
            continue
    return []


def missing_detail_references() -> list[dict]:
    return [
        {"reference": "15/S401", "referenced_by": ["S101-DET-06"],
         "printed_on_named_sheet": False,
         "status": "CONFLICTED",
         "explanation": ("M1.24 OCR read 15/S401.  The M1.26 re-read of the "
                         "same callout is 20/S401.  S401 has no detail 15.  "
                         "Detail 15 exists on S302, a concrete details sheet, "
                         "so the steel reference is invalid."),
         "resolution": "M1_26_REREAD_CORRECTED_TO_20_S401"},
        {"reference": "3/S402", "referenced_by": ["S101-DET-22"],
         "printed_on_named_sheet": False,
         "status": "CONFLICTED",
         "explanation": ("M1.24 OCR read 3/S402.  The exact source box is the "
                         "39/S402 symbol (number partially clipped); S402 has "
                         "no detail 3."),
         "resolution": "DUPLICATE_OBSERVATION_OF_39_S402"},
        {"reference": "3/S401", "referenced_by": ["S102-DET-09",
                                                  "S102-DET-10"],
         "printed_on_named_sheet": False,
         "status": "CONFLICTED",
         "explanation": ("M1.24 OCR read 3/S401 for two callouts.  The M1.26 "
                         "re-reads are 33/S401 and 30/S401.  S401 has no "
                         "detail 3."),
         "resolution": "M1_26_REREAD_CORRECTED_TO_33_AND_30_S401"},
        {"reference": "detail 27", "referenced_by": [],
         "printed_on_named_sheet": False,
         "status": "NOT_OBSERVED",
         "explanation": ("No DETAIL 27 title or title block was observed on "
                         "S401 or S402.  The printed steel detail numbers run "
                         "20-26, 28-38 on S401 and 39-41 on S402."),
         "resolution": "NUMBERING_GAP_RECORDED_NOT_INFERRED"},
    ]


# ---------------------------------------------------------------------------
# Associations
# ---------------------------------------------------------------------------
_SCHEDULE_SECTION_TO_MARKS = {
    "250PFC": ["B6"],
    "200PFC": ["B7", "C2"],
    "250UC73": ["B15"],
    "89x6 SHS": ["C1"],
    "150UB18": ["B14"],
    "200UB30": ["B2"],
    "75x5 SHS": ["B16"],
    "250x250x8 SHS": ["B17"],
    "2/190x45": ["B1"],
    "190x45 SG8": ["J2"],
}


def build_associations(details: list[dict]) -> list[dict]:
    rows: list[dict] = []
    index = 0

    def add(detail_id, mark, basis, evidence_for, evidence_against,
            status, note=""):
        nonlocal index
        index += 1
        rows.append({
            "association_id": f"ASSO-{index:03d}",
            "detail_id": detail_id,
            "proposed_member_mark": mark,
            "proposed_member_occurrence_id": None,
            "binding_level": "MARK_LEVEL",
            "occurrence_binding_status": "UNRESOLVED",
            "basis": basis,
            "evidence_for": evidence_for,
            "evidence_against": evidence_against,
            "status": status,
            "confirmed": False,
            "note": note,
            "review_status": "PENDING_REVIEW",
            "review_decision": None,
        })

    # Explicit marks printed in the detail.
    explicit = {
        "S401-D20": ["B15"], "S401-D24": ["J2"], "S401-D26": ["B15"],
        "S401-D29": ["B1", "B2"], "S401-D30": ["C1"], "S401-D33": ["B1"],
        "S401-D38": ["B15", "B16", "B17"],
    }
    extra_against = {
        ("S401-D38", "B17"): (
            "The detail writes '250 SHS' without a thickness; the M1.23 "
            "schedule writes 250x250x8 SHS.  The detail designation is "
            "partial and is not treated as a conflict."),
        ("S401-D24", "J2"): (
            "J2 is a floor-schedule mark on S101, not a member occurrence "
            "carried in the M1.24 plan-occurrence set; the association is "
            "mark-level only and has no occurrence target."),
    }
    for detail_id, marks in explicit.items():
        for mark in marks:
            against = [{"evidence_kind": "NO_OCCURRENCE_LEVEL_EVIDENCE",
                        "text": "No leader, grid endpoint or occurrence "
                                "identifier binds the detail to a specific "
                                "member occurrence."}]
            if (detail_id, mark) in extra_against:
                against.append({
                    "evidence_kind": "SOURCE_DESIGNATION_LIMITATION",
                    "text": extra_against[(detail_id, mark)]})
            add(detail_id, mark, "EXPLICIT_MARK_IN_DETAIL",
                [{"evidence_kind": "EXPLICIT_MARK_IN_DETAIL",
                  "text": f"{mark} is written in the source detail.",
                  "source": f"detail_images/{detail_id}.png"}],
                against,
                "MARK_LEVEL_SUPPORTED",
                "Mark-level support only; no occurrence is bound.")

    # Section match, optionally corroborated by a plan mark adjacent to a
    # callout.  Section match alone is not identity.
    section_rows = [
        ("S401-D21", "B6", "250PFC", True),
        ("S401-D22", "B6", "250PFC", False),
        ("S401-D25", "C1", "89x6 SHS", False),
        ("S401-D30", "B16", "75x5 SHS", False),
        ("S401-D32", "B2", "200UB30", False),
        ("S401-D32", "B7", "200PFC", False),
        ("S401-D32", "C2", "200PFC", False),
        ("S402-D39", "B14", "150UB18", True),
    ]
    for detail_id, mark, section, plan_corroboration in section_rows:
        basis = ["SECTION_MATCH_TO_SCHEDULE"]
        if plan_corroboration:
            basis.append("PLAN_MARK_ADJACENT_TO_CALLOUT")
        evidence_for = [{
            "evidence_kind": "SECTION_MATCH_TO_SCHEDULE",
            "text": f"Detail section {section} matches schedule mark {mark}.",
            "source": "M1.23 schedule"}]
        if plan_corroboration:
            evidence_for.append({
                "evidence_kind": "PLAN_MARK_ADJACENT_TO_CALLOUT",
                "text": f"The plan mark {mark} is adjacent to the callout for "
                        f"{detail_id}; this is proximity evidence, not a "
                        "leader endpoint.",
                "source": "M1.26 high-resolution plan crop"})
        evidence_against = [{
            "evidence_kind": "SECTION_MATCH_NOT_IDENTITY",
            "text": "A matching section is not proof of physical identity; "
                    "multiple members can share a section."}]
        if detail_id == "S401-D32" and mark in ("B7", "C2"):
            evidence_against.append({
                "evidence_kind": "SECTION_SHARED_BY_TWO_MARKS",
                "text": "200PFC is shared by marks B7 and C2 in the M1.23 "
                        "schedule; no mark is established."})
        add(detail_id, mark, "+".join(basis), evidence_for, evidence_against,
            "CANDIDATE_MARK_LEVEL" if plan_corroboration
            else "SECTION_MATCH_ONLY",
            "Section-level evidence only; not a binding." if not
            plan_corroboration else
            "Section match plus adjacent plan mark; still not an occurrence "
            "binding.")

    # Details with no member mark or section match are retained as unbound.
    unbound = [
        ("S401-D23", "Section family PFC/UC is ambiguous; no mark is written."),
        ("S401-D28", "Member above the base plate is not shown."),
        ("S401-D31", "No member designation; balustrade post base only."),
        ("S401-D34", "Sections are 'as specified'; no designation."),
        ("S401-D35", "Section is 'as specified'; no designation."),
        ("S401-D36", "Section is 'as specified'; no designation."),
        ("S401-D37", "Joist and beam are 'as specified'; no designation."),
        ("S402-D40", "No member designation is written."),
        ("S402-D41", "Supported member is not shown or designated."),
    ]
    for detail_id, why in unbound:
        add(detail_id, None, "NO_EXPLICIT_BINDING_EVIDENCE", [],
            [{"evidence_kind": "NO_MARK_OR_SECTION_MATCH", "text": why}],
            "UNRESOLVED",
            "Retained as an unbound steel detail.  No association is "
            "proposed.")

    # Preserve the M1.25 interface proximity observations as explicitly
    # non-binding rows.
    try:
        reviewed = json.loads(M1_25_MODEL.read_text(encoding="utf-8"))
        for review in reviewed.get("connection_interface_reviews", []):
            proposal = review.get("machine_proposal", {})
            for ref in proposal.get("nearby_detail_references", []):
                index += 1
                rows.append({
                    "association_id": f"ASSO-{index:03d}",
                    "detail_id": None,
                    "proposed_member_mark": None,
                    "proposed_member_occurrence_id": None,
                    "binding_level": "INTERFACE_PROXIMITY",
                    "occurrence_binding_status": "UNRESOLVED",
                    "basis": "INTERFACE_PROXIMITY_ONLY",
                    "evidence_for": [{
                        "evidence_kind": "INTERFACE_PROXIMITY_ONLY",
                        "text": f"{ref.get('reference')} is near interface "
                                f"{review.get('target_id')} at normalised "
                                f"distance {ref.get('distance_normalized')}."
                    }],
                    "evidence_against": [{
                        "evidence_kind": "PROXIMITY_IS_NOT_BINDING",
                        "text": "Nearby is not bound; no leader endpoint or "
                                "explicit reference chain was read."}],
                    "status": "PROXIMITY_ONLY_NO_BINDING",
                    "confirmed": False,
                    "note": ("Preserved from M1.25 for traceability.  This row "
                             "must never be promoted by proximity."),
                    "review_status": "PENDING_REVIEW",
                    "review_decision": None,
                })
    except (OSError, json.JSONDecodeError):
        pass
    return rows


# ---------------------------------------------------------------------------
# Connections and gap register
# ---------------------------------------------------------------------------
def build_connections(details: list[dict]) -> list[dict]:
    connections = []
    for index, detail in enumerate(details, 1):
        f = detail["engineering_fields"]
        connection_type = detail["connection_type"]
        gaps = build_gaps(detail)
        connections.append({
            "connection_id": f"CONN-{index:03d}",
            "detail_id": detail["detail_id"],
            "source_sheet": detail["drawing_sheet"],
            "source_revision": detail["drawing_revision"],
            "source_page": detail["page"],
            "member_marks_named": [m["value"] for m in f["marks"]],
            "sections_named": [s["value"] for s in f["sections"]],
            "connection_type": connection_type,
            "structural_role": detail["structural_role"],
            "engineering_fields": {
                "plates": f["plates"],
                "cleats": f["cleats"],
                "end_plates": f["end_plates"],
                "gussets": f["gussets"],
                "stiffeners": f["stiffeners"],
                "bolts": f["bolts"],
                "holes": f["holes"],
                "welds": f["welds"],
                "anchors": f["anchors"],
                "screws": f["screws"],
                "studs": f["studs"],
                "bars": f["bars"],
                "dimensions": f["dimensions"],
                "material_grade": detail["material_grade"],
                "hole_diameter": detail["hole_diameter"],
            },
            "explicit_general_notes_vs_connection_requirement": {
                "connection_specific_notes": [
                    n["value"] for n in f["notes"]
                    if n["status"] == "OBSERVED"],
                "general_notes_reused_as_connection_requirement": False,
                "note": ("General notes are recorded as notes only.  No "
                         "general note is promoted to a connection-specific "
                         "requirement."),
            },
            "gap_register_ids": [g["gap_id"] for g in gaps],
            "binding_status": "UNRESOLVED",
            "confirmed": False,
            "review_status": "PENDING_REVIEW",
            "review_decision": None,
        })
    return connections


_GAP_CATEGORIES = (
    "SPECIFIED_STRUCTURAL_DESIGN_INFORMATION",
    "EXTRACTED_FABRICATION_RELEVANT_INFORMATION",
    "INFORMATION_REQUIRING_INTERPRETATION",
    "INFORMATION_MISSING_FROM_SOURCE",
    "INFORMATION_REQUIRING_ENGINEERING_CLARIFICATION",
)


def build_gaps(detail: dict) -> list[dict]:
    f = detail["engineering_fields"]
    did = detail["detail_id"]
    specified = []
    for group in ("members", "sections", "plates", "cleats", "end_plates",
                  "stiffeners", "bolts", "welds", "anchors", "screws",
                  "studs", "bars", "dimensions"):
        for item in f[group]:
            if item["status"] == "OBSERVED":
                specified.append(item["value"])
    extracted = [f"{group}:{item['value']}" for group in
                 ("plates", "cleats", "end_plates", "bolts", "welds",
                  "anchors", "screws", "studs", "bars", "straps",
                  "washers")
                 for item in f[group] if item["status"] == "OBSERVED"]
    needing_interpretation = [
        item["value"] for group in ("plates", "cleats", "stiffeners", "welds",
                                    "sections", "bolts")
        for item in f[group] if item["status"] in ("AMBIGUOUS", "CONFLICTED")]
    abbreviations = {"EA", "FWAR", "B.S.", "B.S", "FLGS", "PFCUC"}
    for group in ("plates", "cleats", "stiffeners", "welds", "sections",
                  "bolts"):
        for item in f[group]:
            if item["status"] != "OBSERVED":
                continue
            tokens = set(re.split(r"[^A-Za-z.]+", str(item["value"]).upper()))
            if tokens & abbreviations and item["value"] not in \
                    needing_interpretation:
                needing_interpretation.append(
                    f"{item['value']} (source abbreviation not expanded)")
    connection_type = str(detail["connection_type"].get("value") or "")
    fastener_items = (f["bolts"] + f["anchors"] + f["screws"] + f["studs"])
    fastener_observed = any(
        item["status"] == "OBSERVED" for item in fastener_items)
    weld_observed = any(
        item["status"] == "OBSERVED" for item in f["welds"])
    needs_fasteners = any(key in connection_type for key in
                          ("BOLTED", "CHEMSET", "ANCHORED", "SCREWED",
                           "STUD"))
    stud_observed = any(
        item["status"] == "OBSERVED" for item in f["studs"])
    needs_welds = (("WELD" in connection_type and not stud_observed)
                   or weld_observed)
    needs_plate = any(key in connection_type for key in ("PLATE", "CLEAT"))
    missing = []
    if not any(item["status"] == "OBSERVED" for item in f["sections"]):
        missing.append("member/section designation")
    if needs_fasteners and not fastener_observed:
        missing.append("fastener size and quantity")
    if needs_welds and not weld_observed:
        missing.append("weld size/type")
    if needs_plate and not any(item["status"] == "OBSERVED"
                               for item in f["plates"] + f["cleats"]
                               + f["end_plates"]):
        missing.append("plate thickness/dimensions")
    if not any(item["status"] == "OBSERVED" for item in f["dimensions"]):
        missing.append("connection dimensions")
    if detail["material_grade"]["status"] != "OBSERVED":
        missing.append("material grade")
    if detail["hole_diameter"]["status"] != "OBSERVED":
        missing.append("hole diameter")
    clarification = []
    for note in f["notes"]:
        text = str(note["value"] or "").upper()
        if "AGREED WITH ENGINEER" in text or "REFER TABLE" in text:
            clarification.append(note["value"])
    if detail["connection_type"]["status"] not in ("OBSERVED",):
        clarification.append("connection type is not explicitly stated")
    if detail["structural_role"]["status"] == "AMBIGUOUS":
        clarification.append(
            "structural role is inferred, not stated; confirm intended role")
    clarification = list(dict.fromkeys(clarification))
    return [{
        "gap_id": f"GAP-{did}",
        "detail_id": did,
        "categories": {
            "SPECIFIED_STRUCTURAL_DESIGN_INFORMATION": specified,
            "EXTRACTED_FABRICATION_RELEVANT_INFORMATION": extracted,
            "INFORMATION_REQUIRING_INTERPRETATION": needing_interpretation,
            "INFORMATION_MISSING_FROM_SOURCE": sorted(set(missing)),
            "INFORMATION_REQUIRING_ENGINEERING_CLARIFICATION": clarification,
        },
        "fabrication_drawing_possible": False,
        "reason_not_possible": ("The source detail does not uniquely state "
                                "every dimension, material, hole diameter and "
                                "connection role required for a fabrication "
                                "drawing; no values are filled in."),
        "review_status": "PENDING_REVIEW",
        "review_decision": None,
    }]


# ---------------------------------------------------------------------------
# Model assembly, ledger, fingerprint
# ---------------------------------------------------------------------------
def _sha(path: Path) -> str | None:
    try:
        return hashlib.sha256(Path(path).read_bytes()).hexdigest()
    except OSError:
        return None


def _load(path: Path) -> dict:
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def source_identity() -> dict:
    return {
        "schema": "steelspec-structural-source-identity-1",
        "file": str(SOURCE_FILE),
        "sha256": _sha(SOURCE_FILE),
        "size_bytes": SOURCE_FILE.stat().st_size if SOURCE_FILE.exists()
        else None,
        "page_count": EXPECTED_PAGE_COUNT,
        "expected_sha256": EXPECTED_SOURCE_SHA256,
        "identity_verified": _sha(SOURCE_FILE) == EXPECTED_SOURCE_SHA256,
    }


def input_identity() -> dict:
    m24 = _load(M1_24_MODEL)
    m25 = _load(M1_25_MODEL)
    m23 = _load(M1_23_SCHEDULE)
    return {
        "m1_23": {"file": str(M1_23_SCHEDULE), "sha256": _sha(M1_23_SCHEDULE),
                  "schema": m23.get("schema"),
                  "fingerprint": m23.get("fingerprint")},
        "m1_24": {"file": str(M1_24_MODEL), "sha256": _sha(M1_24_MODEL),
                  "schema": m24.get("schema"),
                  "fingerprint": m24.get("fingerprint")},
        "m1_25": {"file": str(M1_25_MODEL), "sha256": _sha(M1_25_MODEL),
                  "schema": m25.get("schema"),
                  "fingerprint": m25.get("fingerprint"),
                  "review_ledger_fingerprint":
                      (m25.get("review_ledger") or {}).get("fingerprint"),
                  "decision_count":
                      len((m25.get("review_ledger") or {}).get(
                          "decisions", []))},
    }


def empty_ledger() -> dict:
    ledger = {
        "schema": DECISION_SCHEMA,
        "version": DECISION_VERSION,
        "ledger_id": "M1.26-UNREVIEWED",
        "decisions": [],
        "status": "NO_HUMAN_DECISIONS_RECORDED",
    }
    ledger["fingerprint"] = ledger_fingerprint(ledger)
    return ledger


def ledger_fingerprint(ledger: Mapping[str, Any]) -> str:
    payload = {k: v for k, v in ledger.items() if k != "fingerprint"}
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"),
                           ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def model_fingerprint(model: Mapping[str, Any]) -> str:
    payload = {k: v for k, v in model.items()
               if k not in ("fingerprint", "generated_at_utc")}
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"),
                           ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def build_model(crop_hashes: Mapping[str, str] | None = None,
                decisions_path: Path | None = None,
                generated_at_utc: str | None = None,
                render_dir: Path | None = None,
                ocr_counts: Mapping[str, int] | None = None) -> dict:
    crop_hashes = crop_hashes or {}
    ocr_counts = ocr_counts or {}
    render_dir = Path(render_dir) if render_dir is not None else Path(
        "/tmp/m1_26")
    specs = detail_specs()
    for spec in specs:
        spec["crop_sha256"] = crop_hashes.get(spec["detail_id"])
    details = [build_detail(spec) for spec in specs]
    for detail in details:
        detail["provenance"]["ocr_observation_count"] = ocr_counts.get(
            detail["detail_id"])
    callouts = plan_callout_verification()
    associations = build_associations(details)
    connections = build_connections(details)
    gaps = []
    for detail in details:
        gaps.extend(build_gaps(detail))
    ledger = empty_ledger()
    if decisions_path is not None:
        supplied = _load(Path(decisions_path))
        supplied.setdefault("schema", DECISION_SCHEMA)
        supplied.setdefault("version", DECISION_VERSION)
        supplied.setdefault("status", "HUMAN_DECISIONS_RECORDED")
        ledger = supplied
        ledger["fingerprint"] = ledger_fingerprint(ledger)

    accounting = {
        "detail_count": len(details),
        "details_by_sheet": {
            "S401": sum(1 for d in details if d["drawing_sheet"] == "S401"),
            "S402": sum(1 for d in details if d["drawing_sheet"] == "S402"),
        },
        "plan_callout_verifications": len(callouts),
        "m1_24_steel_callouts": sum(
            1 for c in callouts if c["m1_24_callout_id"]),
        "additional_callouts": sum(
            1 for c in callouts if not c["m1_24_callout_id"]),
        "callout_disagreements": sum(
            1 for c in callouts
            if c["agreement"] in ("NUMBER_DISAGREES", "SHEET_DISAGREES",
                                  "BOTH_DISAGREE")),
        "associations": len(associations),
        "associations_mark_level_supported": sum(
            1 for a in associations if a["status"] == "MARK_LEVEL_SUPPORTED"),
        "associations_candidate_mark_level": sum(
            1 for a in associations
            if a["status"] == "CANDIDATE_MARK_LEVEL"),
        "associations_section_match_only": sum(
            1 for a in associations
            if a["status"] == "SECTION_MATCH_ONLY"),
        "associations_proximity_only": sum(
            1 for a in associations
            if a["status"] == "PROXIMITY_ONLY_NO_BINDING"),
        "associations_unresolved": sum(
            1 for a in associations if a["status"] == "UNRESOLVED"),
        "occurrence_bindings_confirmed": 0,
        "connections": len(connections),
        "connections_confirmed": 0,
        "gaps": len(gaps),
        "decision_count": len(ledger.get("decisions", [])),
        "reviewers": sorted({
            d.get("reviewer") for d in ledger.get("decisions", [])
            if d.get("reviewer")}),
        "automatic_promotions": 0,
    }
    model = {
        "schema": SCHEMA,
        "version": VERSION,
        "milestone": "M1.26",
        "generated_at_utc": generated_at_utc or datetime.now(
            timezone.utc).isoformat(),
        "source": source_identity(),
        "input_milestones": input_identity(),
        "coordinate_system": {
            "kind": "normalized_page_coordinates",
            "origin": "top-left",
            "x": "0..1 left-to-right",
            "y": "0..1 top-to-bottom",
            "units": "dimensionless page fraction",
            "physical_units": None,
            "note": ("No physical scale is applied.  Source text dimensions "
                     "are recorded as written; their unit is not assumed."),
        },
        "dimension_unit_policy": {
            "assumed_unit": None,
            "dimension_values_are": "SOURCE_TEXT_VERBATIM",
            "note": ("Dimensions such as 600, 75, 250x10 or 50x50x3mm are "
                     "quoted exactly as written.  No unit is assigned to a "
                     "bare number and no scaled measurement is derived."),
        },
        "detail_pages": {
            sheet: {
                "page": info["page"], "revision": info["revision"],
                "render": info["render"],
                "render_sha256": _sha(render_dir / info["render"]),
            } for sheet, info in DETAIL_PAGES.items()},
        "detail_register": details,
        "plan_callout_verification": callouts,
        "missing_detail_references": missing_detail_references(),
        "connections": connections,
        "detail_to_member_associations": associations,
        "fabrication_information_gap_register": gaps,
        "review_ledger": ledger,
        "review_status": ("NO_HUMAN_DECISIONS_RECORDED"
                          if not ledger.get("decisions")
                          else "HUMAN_DECISIONS_RECORDED"),
        "limitations": [
            "Detail text was read from 300 dpi crops by operator-assisted "
            "visual reading, with macOS Vision OCR as a finding aid.  Every "
            "field remains subject to qualified human review.",
            "No material grade is written on any steel detail; none is "
            "inferred.",
            "No hole diameter is written on any steel detail; none is "
            "inferred.",
            "Source abbreviations are preserved and not expanded: EA, FWAR, "
            "B.S., FLGS, PFCUC.",
            "A dimension written as a bare number is recorded as written; "
            "no unit and no scaled measurement are assumed.",
            "Detail-to-member associations are mark/section level only.  No "
            "member occurrence is bound.",
            "Plan callout re-reads are not reviewer decisions.  Every "
            "disagreement remains review-required.",
            "No connection capacity, adequacy, design intent or fabrication "
            "readiness is asserted.",
        ],
        "engineering_approval": False,
        "fabrication_ready": False,
        "accounting": accounting,
    }
    model["fingerprint"] = model_fingerprint(model)
    if decisions_path is not None:
        problems = validate_decision_ledger(ledger, model)
        model["review_ledger_validation"] = {
            "valid": not problems, "problems": problems}
        apply_decisions(model, ledger)
        model["fingerprint"] = model_fingerprint(model)
    return model


def apply_decisions(model: dict, ledger: Mapping[str, Any]) -> None:
    """Attach reviewer decisions to the matching targets, keeping machine
    observations untouched.  The reviewer value is written beside the machine
    value, never over it."""
    by_target: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for event in ledger.get("decisions", []):
        by_target[(event.get("target_type"),
                   event.get("target_id"))].append(event)
    mapping = {
        "DETAIL_INTERPRETATION": ("detail_register", "detail_id"),
        "DETAIL_TO_MEMBER_ASSOCIATION": ("detail_to_member_associations",
                                         "association_id"),
        "PLAN_CALLOUT_VERIFICATION": ("plan_callout_verification",
                                      "verification_id"),
    }
    for target_type, (collection, key) in mapping.items():
        for item in model.get(collection, []):
            events = by_target.get((target_type, item.get(key)), [])
            if not events:
                continue
            events = sorted(events, key=lambda e: e.get(
                "reviewed_at_utc", ""))
            latest = events[-1]
            item["review_history"] = events
            item["review_decision"] = latest
            item["reviewed_value"] = latest.get("approved_value")
            item["review_status"] = {
                "CONFIRM": "CONFIRMED",
                "CORRECT": "CORRECTED",
                "REJECT": "REJECTED",
                "UNRESOLVED": "UNRESOLVED",
                "DEFER": "DEFERRED",
            }.get(latest.get("decision"), "PENDING_REVIEW")
            item["confirmed"] = (
                latest.get("decision") in ("CONFIRM", "CORRECT")
                and target_type == "DETAIL_TO_MEMBER_ASSOCIATION"
                and latest.get("approved_value") is not None
                and item.get("binding_level") == "MARK_LEVEL")
    # Reviewer-confirmed associations are the only place a confirmation can
    # appear; occurrence binding still requires an occurrence payload.
    for item in model.get("detail_to_member_associations", []):
        approved = item.get("reviewed_value")
        if item.get("confirmed") and isinstance(approved, Mapping):
            occurrence = approved.get("member_occurrence_id")
            if occurrence:
                item["proposed_member_occurrence_id"] = occurrence
                item["occurrence_binding_status"] = "REVIEWER_CONFIRMED"
                item["binding_level"] = "OCCURRENCE_LEVEL"
    model["accounting"]["decision_count"] = len(
        ledger.get("decisions", []))
    model["accounting"]["occurrence_bindings_confirmed"] = sum(
        1 for item in model.get("detail_to_member_associations", [])
        if item.get("occurrence_binding_status") == "REVIEWER_CONFIRMED")
    model["accounting"]["connections_confirmed"] = sum(
        1 for item in model.get("connections", [])
        if item.get("confirmed"))


def _parse_timestamp(value: Any) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def validate_decision_ledger(ledger: Mapping[str, Any], model: Mapping[str,
                                                                      Any]) -> list[str]:
    problems: list[str] = []
    if ledger.get("schema") != DECISION_SCHEMA:
        problems.append(f"ledger schema is {ledger.get('schema')!r}")
    if ledger.get("version") != DECISION_VERSION:
        problems.append(f"ledger version is {ledger.get('version')!r}")
    if ledger.get("fingerprint") != ledger_fingerprint(ledger):
        problems.append("ledger fingerprint does not match the payload")
    targets = {
        "DETAIL_INTERPRETATION": {
            d["detail_id"] for d in model.get("detail_register", [])},
        "DETAIL_TO_MEMBER_ASSOCIATION": {
            a["association_id"]
            for a in model.get("detail_to_member_associations", [])},
        "PLAN_CALLOUT_VERIFICATION": {
            c["verification_id"]
            for c in model.get("plan_callout_verification", [])},
    }
    decision_ids: set[str] = set()
    event_ids: set[str] = set()
    for index, event in enumerate(ledger.get("decisions", [])):
        label = f"decision[{index}]"
        did = event.get("decision_id")
        eid = event.get("review_event_id")
        if not did:
            problems.append(f"{label}: missing decision_id")
        elif did in decision_ids:
            problems.append(f"{label}: duplicate decision_id {did}")
        decision_ids.add(did)
        if not eid:
            problems.append(f"{label}: missing review_event_id")
        elif eid in event_ids:
            problems.append(f"{label}: duplicate review_event_id {eid}")
        event_ids.add(eid)
        ttype = event.get("target_type")
        if ttype not in DECISION_TYPES:
            problems.append(f"{label}: unknown target_type {ttype!r}")
            continue
        if event.get("target_id") not in targets[ttype]:
            problems.append(
                f"{label}: target {event.get('target_id')!r} is not a "
                f"{ttype} target")
        decision = event.get("decision")
        if decision not in DECISION_VALUES:
            problems.append(f"{label}: unknown decision {decision!r}")
        if not str(event.get("reviewer") or "").strip():
            problems.append(f"{label}: missing reviewer")
        if not _parse_timestamp(event.get("reviewed_at_utc")):
            problems.append(f"{label}: missing/invalid reviewed_at_utc")
        if not str(event.get("reason") or "").strip():
            problems.append(f"{label}: missing reason")
        if "previous_value" not in event:
            problems.append(f"{label}: missing previous_value")
        evidence = event.get("source_evidence")
        if not isinstance(evidence, list) or not evidence:
            problems.append(f"{label}: missing source_evidence")
            evidence = []
        approved = event.get("approved_value")
        if decision in ("CONFIRM", "CORRECT"):
            if approved is None:
                problems.append(f"{label}: {decision} requires "
                                "approved_value")
            if decision == "CORRECT" and approved == event.get(
                    "previous_value"):
                problems.append(f"{label}: CORRECT approved_value equals "
                                "previous_value")
            if ttype == "DETAIL_TO_MEMBER_ASSOCIATION":
                kinds = {
                    (item.get("evidence_kind") if isinstance(item, Mapping)
                     else item) for item in evidence}
                if not kinds.intersection(EXPLICIT_BINDING_EVIDENCE):
                    problems.append(
                        f"{label}: association confirmed without explicit "
                        "binding evidence")
                if not isinstance(approved, Mapping) or not approved.get(
                        "member_mark"):
                    problems.append(
                        f"{label}: association confirmation requires an "
                        "approved member_mark")
        else:
            if approved is not None:
                problems.append(f"{label}: {decision} must carry a null "
                                "approved_value")
    return problems
