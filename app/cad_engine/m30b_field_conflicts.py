"""M31 — the accepted M30B field conflict for SS-PT-0014.

M30B established that the four M16 items on the plate are CHEMICAL ANCHORS (chemsets), not
the two M16 8.8/S bolts.  The 8.8/S bolts belong to the separate 10 mm web cleat SS-PT-0013.
The M13 capture read "4 - M16 8.8 CHEMESETS" and the package inherited that over-read.  The
original detail prints no grade for the four chemical anchors, so the 8.8 attribution is
CONFLICTED.  M31 preserves the raw capture but does not admit 8.8 as the anchor grade.

This module is data only.  It reads no file and makes no engineering decision.
"""
from __future__ import annotations

from app.cad_engine.field_conflict_overlay import FieldConflict

__all__ = [
    "M30B_SS_PT_0014_ANCHOR_GRADE",
    "M30B_FIELD_CONFLICTS",
]

M30B_SS_PT_0014_ANCHOR_GRADE = FieldConflict(
    conflict_id="M30B-SS-PT-0014-ANCHOR-GRADE",
    entity_type="PART",
    entity_id="SS-PT-0014",
    field="bolt_grade",
    recorded_value="8.8",
    recorded_value_source=(
        "M13 capture raw value '4 - M16 8.8 CHEMESETS'; retained as historical capture, "
        "not admitted as a design grade"),
    original_design_evidence=(
        "Detail 41/S101 prints '10mm PL + 4 - M16 CHEMSETS' and no grade for the four "
        "chemical anchors. The '2 - M16 8.8/S BOLTS' belong to the separate 10mm web "
        "cleat SS-PT-0013 (SS-41-S101-P13-01), not to the four plate anchors."),
    citations=(
        "38958_60 Sarsfield Structural drawings.pdf S402 page 13 rev B detail 41/S101",
        "STEELSPEC-A006-M30B-TARGETED-EVIDENCE-RECOVERY-2026-11-06.md §3 and §4",
    ),
    required_resolution=(
        "Confirm the specification and grade of the four M16 chemical anchors and "
        "explicitly resolve the unsupported 8.8 classification (M30C Q5)."),
    resolution_authority="Responsible structural engineer",
)

M30B_FIELD_CONFLICTS = (M30B_SS_PT_0014_ANCHOR_GRADE,)
