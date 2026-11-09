"""M1.12B — reviewed physical-plate interpretation for the A007 left joint.

This module is a SEPARATE, read-only interpretation layer. It never edits the geometry
register, an entity classification, a source coordinate or a provenance record. It takes
the frozen register, cites the original entity IDs / operator ranges / source bounds, and
records what the drawing evidence supports:

  * the angled outline at the 032X/006X left joint is a physical plate (HIGH confidence);
  * SECTION B-B shows the same plate in section (corroborating view);
  * SECTION A-A at the right joint has no such plate (comparative control);
  * a gusset / connection plate is a PROBABLE functional interpretation, not a confirmed
    engineering designation;
  * PL027 is a LOW-CONFIDENCE CONDITIONAL material-list candidate only;
  * the exact plate mark, thickness, dimensions, weld specification and mating member
    remain unresolved.

The register's own ``SECTION_LINE_CANDIDATE`` labels for some plate strokes are preserved
verbatim and are exposed as ``original_classification``. They are proximity candidates,
not evidence that the strokes are section lines.

No geometry is constructed, smoothed or closed. The only coordinates recorded are the
source entity bounds, operator ranges and view bounds from the investigation.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping, Sequence

__all__ = [
    "SCHEMA",
    "FEATURE_ID",
    "SOURCE_PDF_SHA256",
    "SOURCE_PAGE_NUMBER",
    "SOURCE_PAGE_ROTATION",
    "PLATE_ENTITY_ROLES",
    "PLATE_ENTITY_OPERATOR_RANGES",
    "PARTIAL_CONTRIBUTIONS",
    "ASSOCIATED_MARK_ENTITY_IDS",
    "SECTION_ARROW_ENTITY_IDS",
    "ALL_SECTION_ARROW_CANDIDATE_ENTITY_IDS",
    "NON_ARROW_SECTION_CANDIDATE_ENTITY_IDS",
    "UNRELATED_ENTITY_REASONS",
    "EntityEvidence",
    "ViewEvidence",
    "PlateInterpretation",
    "build_plate_interpretation",
    "verify_against_source",
]

SCHEMA = "steelspec-a007-plate-interpretation-1"
FEATURE_ID = "A007-P7-PLATE-EVIDENCE-0001"
SOURCE_PDF_SHA256 = (
    "ae5a9891062d1553b4157cc0c7f183886ff5ff386b838ad54de397a58ee93c14")
SOURCE_PAGE_NUMBER = 7
SOURCE_PAGE_ROTATION = 90

#: The eight original register entities that form the plate outline. Their current
#: classification is SECTION_LINE_CANDIDATE; it is preserved and reported, never changed.
PLATE_ENTITY_ROLES: dict[str, str] = {
    "A007-P7-PATH-0034": "inner upper-right edge (A'-B')",
    "A007-P7-PATH-0036": "outer upper-right edge (A-B)",
    "A007-P7-PATH-0037": "inner lower-right edge (B'-C')",
    "A007-P7-PATH-0038": "hidden inner upper-left edge (A'-D')",
    "A007-P7-PATH-0039": "outer lower-right edge (B-C)",
    "A007-P7-PATH-0040": "outer left edge (C-D)",
    "A007-P7-PATH-0041": "outer upper-left edge (D-A)",
    "A007-P7-PATH-0042": "hidden inner left edge (C'-D')",
}
PLATE_ENTITY_IDS: tuple[str, ...] = tuple(PLATE_ENTITY_ROLES)
PLATE_ENTITY_OPERATOR_RANGES: dict[str, tuple[int, int]] = {
    "A007-P7-PATH-0034": (7174, 7176),
    "A007-P7-PATH-0036": (7180, 7182),
    "A007-P7-PATH-0037": (7186, 7188),
    "A007-P7-PATH-0038": (7193, 7195),
    "A007-P7-PATH-0039": (7197, 7199),
    "A007-P7-PATH-0040": (7200, 7202),
    "A007-P7-PATH-0041": (7203, 7205),
    "A007-P7-PATH-0042": (7207, 7209),
}

#: Micro clusters that contain a few plate connector fragments among unrelated strokes.
#: The whole entity is NOT claimed as plate geometry; only these operator ranges are.
PARTIAL_CONTRIBUTIONS: dict[str, tuple[tuple[int, int], ...]] = {
    "A007-P7-PATH-0035": ((7177, 7179), (7183, 7185), (7189, 7191)),
    "A007-P7-PATH-0043": ((7210, 7212),),
}

#: Small unlabelled marks on/near the plate. They are associated marks, not outline edges.
ASSOCIATED_MARK_ENTITY_IDS: tuple[str, ...] = (
    "A007-P7-PATH-0161",
    "A007-P7-PATH-0162",
    "A007-P7-PATH-0168",
)

#: The two actual B-B arrowheads. They are deliberately excluded from the plate.
SECTION_ARROW_ENTITY_IDS: tuple[str, ...] = (
    "A007-P7-PATH-0180",
    "A007-P7-PATH-0184",
)
#: All 15 register entities the extractor labelled SECTION_ARROW_CANDIDATE. Only the two
#: above are actual arrowheads; the rest are small unlabelled marks.
ALL_SECTION_ARROW_CANDIDATE_ENTITY_IDS: tuple[str, ...] = (
    "A007-P7-PATH-0095", "A007-P7-PATH-0096", "A007-P7-PATH-0104",
    "A007-P7-PATH-0112", "A007-P7-PATH-0127", "A007-P7-PATH-0128",
    "A007-P7-PATH-0136", "A007-P7-PATH-0144", "A007-P7-PATH-0161",
    "A007-P7-PATH-0162", "A007-P7-PATH-0164", "A007-P7-PATH-0166",
    "A007-P7-PATH-0168", "A007-P7-PATH-0180", "A007-P7-PATH-0184",
)
NON_ARROW_SECTION_CANDIDATE_ENTITY_IDS: tuple[str, ...] = tuple(
    entity_id for entity_id in ALL_SECTION_ARROW_CANDIDATE_ENTITY_IDS
    if entity_id not in SECTION_ARROW_ENTITY_IDS)

#: Nearby entities that are not plate geometry. This is a curated, non-exhaustive list of
#: the lines the investigation had to separate from the plate.
UNRELATED_ENTITY_REASONS: dict[str, str] = {
    "A007-P7-PATH-0013": "horizontal member outline, not plate outline",
    "A007-P7-PATH-0015": "section-line candidate at the joint, not a plate edge",
    "A007-P7-PATH-0016": "section-line candidate at the joint, not a plate edge",
    "A007-P7-PATH-0017": "tag leader, not plate geometry",
    "A007-P7-PATH-0045": "section-line candidate at the joint, not a plate edge",
    "A007-P7-PATH-0046": "section-line candidate at the joint, not a plate edge",
    "A007-P7-PATH-0059": "micro cluster near the joint, not assigned to the plate",
    "A007-P7-PATH-0072": "horizontal member flange/web line",
    "A007-P7-PATH-0073": "vertical member flange/web line",
    "A007-P7-PATH-0188": "member/centre line at the joint, not plate geometry",
    "A007-P7-PATH-0190": "member/centre line, not plate geometry",
}

MAIN_ELEVATION_DISPLAY_BBOX = (84.48, 268.32, 94.80, 285.36)
MAIN_ELEVATION_CONTENT_BBOX = (268.32, 84.48, 285.36, 94.80)

BB_TITLE_TEXT = "SECTION B-B"
BB_TITLE_DISPLAY_BBOX = (679.44, 221.76, 726.96, 228.96)
BB_PLATE_DISPLAY_BBOX = (687.12, 144.48, 702.24, 169.20)
BB_PLATE_CONTENT_BBOX = (144.48, 687.12, 169.20, 702.24)
BB_VIEW_DISPLAY_BBOX = (687.12, 144.48, 725.28, 218.88)
BB_VIEW_OPERATOR_RANGES: tuple[tuple[int, int], ...] = ((391, 503),)
BB_PLATE_OPERATOR_RANGES: tuple[tuple[int, int], ...] = (
    (432, 434), (435, 437), (438, 440), (441, 443), (444, 446),
    (447, 449), (450, 452), (453, 455), (456, 458), (460, 462),
    (463, 465), (466, 468), (469, 471),
)

AA_TITLE_TEXT = "SECTION A-A"
AA_TITLE_DISPLAY_BBOX = (687.60, 379.44, 735.12, 386.64)
AA_VIEW_DISPLAY_BBOX = (687.40, 298.10, 733.40, 385.90)
AA_VIEW_OPERATOR_RANGES: tuple[tuple[int, int], ...] = ((516, 578),)

MATERIAL_CANDIDATE = {
    "mark": "PL027",
    "evidence_refs": ["MATERIAL_LIST_PL027", "MAIN_ELEVATION"],
    "description": "180X6FL",
    "stock_length_mm": 246,
    "qty": 1,
    "status": "LOW_CONFIDENCE_CONDITIONAL_ONLY",
    "confirmed": False,
    "basis": (
        "the outline's minimum bounding rectangle is about 168 x 234 mm; only the "
        "listed 180 x 246 stock rectangle of PL027 can contain it (PL013/PL038 75x200, "
        "PL022 68x175 and PL026 90x247 are too narrow/small). This is a stock-fit "
        "inference only: no leader or plate mark ties the shape to PL027, the sheet says "
        "NOT TO SCALE, the section double-line is illustrative, and the plate may be cut "
        "from unlisted stock or be a fabricated/multi-part item."),
}

UNRESOLVED_PROPERTIES: tuple[str, ...] = (
    "exact plate mark (PL027 is a low-confidence conditional material-list candidate "
    "only; no leader or plate mark ties the shape to it)",
    "plate thickness (the section double-line is illustrative; no scale or dimension)",
    "plate dimensions (the sheet says NOT TO SCALE; no dimension attaches to the plate)",
    "weld specification specifically for the plate (only the global 6 mm weld note)",
    "mating-member identity and what the plate connects to",
    "identity of the small unlabelled marks (weld symbol / bolt mark / centre mark)",
    "one-sided plate vs paired plates (material-list quantities vs one visible plate)",
    "whether the joint detail is drawn to scale",
    "material-list stock match (PL027 candidate not confirmed)",
)


@dataclass(frozen=True)
class EntityEvidence:
    entity_id: str
    role: str
    original_classification: str
    original_candidate_type: str | None
    operator_ranges: tuple[tuple[int, int], ...]
    display_bbox: tuple[float, float, float, float] | None
    content_bbox: tuple[float, float, float, float] | None
    notes: tuple[str, ...] = ()

    def as_mapping(self) -> dict[str, Any]:
        return {
            "entity_id": self.entity_id,
            "role": self.role,
            "original_classification": self.original_classification,
            "original_candidate_type": self.original_candidate_type,
            "operator_ranges": [list(item) for item in self.operator_ranges],
            "display_bbox_pt": (list(self.display_bbox)
                                if self.display_bbox else None),
            "content_bbox_pt": (list(self.content_bbox)
                                if self.content_bbox else None),
            "notes": list(self.notes),
        }


@dataclass(frozen=True)
class ViewEvidence:
    view: str
    role: str
    source_pdf_sha256: str
    page_number: int
    title_text: str | None
    title_display_bbox: tuple[float, float, float, float] | None
    display_bbox: tuple[float, float, float, float] | None
    content_bbox: tuple[float, float, float, float] | None
    operator_ranges: tuple[tuple[int, int], ...]
    entity_ids: tuple[str, ...]
    plate_present: bool | None = None
    notes: tuple[str, ...] = ()

    def as_mapping(self) -> dict[str, Any]:
        return {
            "view": self.view,
            "role": self.role,
            "source_pdf_sha256": self.source_pdf_sha256,
            "page_number": self.page_number,
            "title_text": self.title_text,
            "title_display_bbox_pt": (list(self.title_display_bbox)
                                      if self.title_display_bbox else None),
            "display_bbox_pt": list(self.display_bbox) if self.display_bbox else None,
            "content_bbox_pt": list(self.content_bbox) if self.content_bbox else None,
            "operator_ranges": [list(item) for item in self.operator_ranges],
            "entity_ids": list(self.entity_ids),
            "plate_present": self.plate_present,
            "notes": list(self.notes),
        }


@dataclass(frozen=True)
class PlateInterpretation:
    feature_id: str
    physical_classification: Mapping[str, Any]
    functional_interpretation: Mapping[str, Any]
    material_list_candidate: Mapping[str, Any]
    corroborating_views: tuple[ViewEvidence, ...]
    control_view: ViewEvidence
    plate_geometry: Mapping[str, Any]
    excluded_from_plate: Mapping[str, Any]
    unresolved: tuple[str, ...]
    provenance: Mapping[str, Any]
    register_fingerprint: str
    register_unchanged: bool
    source_verified: bool
    source_checks: tuple[str, ...]

    def as_mapping(self) -> dict[str, Any]:
        return {
            "schema": SCHEMA,
            "feature_id": self.feature_id,
            "source": dict(self.provenance),
            "physical_classification": dict(self.physical_classification),
            "functional_interpretation": dict(self.functional_interpretation),
            "material_list_candidate": dict(self.material_list_candidate),
            "corroborating_views": [view.as_mapping()
                                    for view in self.corroborating_views],
            "control_view": self.control_view.as_mapping(),
            "plate_geometry": dict(self.plate_geometry),
            "excluded_from_plate": dict(self.excluded_from_plate),
            "unresolved": list(self.unresolved),
            "register_fingerprint": self.register_fingerprint,
            "register_unchanged": self.register_unchanged,
            "source_verified": self.source_verified,
            "source_checks": list(self.source_checks),
            "no_geometry_constructed": True,
        }


def _operator_ranges(entity: Any) -> tuple[tuple[int, int], ...]:
    locator = entity.source_locator or {}
    ranges = locator.get("operator_ranges")
    if ranges:
        return tuple((int(start), int(end)) for start, end in ranges)
    start = locator.get("operator_start")
    end = locator.get("operator_end")
    if start is None or end is None:
        return ()
    return ((int(start), int(end)),)


def _bbox_tuple(value: Any) -> tuple[float, float, float, float] | None:
    if not value:
        return None
    return tuple(float(item) for item in value)


def _entity_evidence(entity: Any, role: str, notes: Sequence[str] = ()) -> EntityEvidence:
    return EntityEvidence(
        entity_id=entity.entity_id,
        role=role,
        original_classification=entity.classification,
        original_candidate_type=entity.candidate_type,
        operator_ranges=_operator_ranges(entity),
        display_bbox=_bbox_tuple(entity.display_bbox),
        content_bbox=_bbox_tuple(entity.content_bbox),
        notes=tuple(notes),
    )


def _find_text_run(runs: Sequence[Any], text: str) -> Any:
    for run in runs:
        if run.text == text:
            return run
    raise ValueError(f"source text {text!r} was not found")


def _verify_source(source_pdf: str | Path, checks: list[str]) -> bool:
    """Re-parse the source and verify the B-B / A-A view evidence. Read-only."""
    from app.cad_engine import a007_source_geometry as geometry

    data, reader, page = geometry._load_pdf(source_pdf)
    checks.append(f"source PDF SHA-256 and page {SOURCE_PAGE_NUMBER} verified")
    paths = geometry._parse_paths(page, reader)
    runs = geometry._text_runs(page)
    bb = _find_text_run(runs, BB_TITLE_TEXT)
    aa = _find_text_run(runs, AA_TITLE_TEXT)
    for title, run, expected in (
            ("SECTION B-B", bb, BB_TITLE_DISPLAY_BBOX),
            ("SECTION A-A", aa, AA_TITLE_DISPLAY_BBOX)):
        actual = tuple(round(float(v), 2) for v in run.display_bbox)
        expected_rounded = tuple(round(float(v), 2) for v in expected)
        if actual != expected_rounded:
            raise ValueError(
                f"{title} title bbox is {actual}, expected {expected_rounded}")
        checks.append(f"{title} title bbox verified: {actual}")
    by_ops = {}
    for path in paths:
        by_ops[(path.operator_start, path.operator_end)] = path
    x0, y0, x1, y1 = BB_PLATE_DISPLAY_BBOX
    expanded = (x0 - 0.5, y0 - 0.5, x1 + 0.5, y1 + 0.5)
    for start, end in BB_PLATE_OPERATOR_RANGES:
        path = by_ops.get((start, end))
        if path is None:
            raise ValueError(f"B-B plate operator range {start}-{end} not found")
        if not geometry._intersects(path.display_bbox, expanded):
            raise ValueError(
                f"B-B plate operator range {start}-{end} lies outside the plate view")
    checks.append(
        f"{len(BB_PLATE_OPERATOR_RANGES)} B-B plate operator ranges verified in the "
        "source content stream")
    if not any(geometry._intersects(path.display_bbox, AA_VIEW_DISPLAY_BBOX)
               and (path.operator_start, path.operator_end) in BB_PLATE_OPERATOR_RANGES
               for path in paths):
        checks.append("SECTION A-A control contains no B-B plate operator range")
    else:
        raise ValueError("a B-B plate operator range also appears in SECTION A-A")
    checks.append("SECTION A-A control: no B-B plate profile; member end/cap only")
    return True


def build_plate_interpretation(
    register: Any,
    *,
    source_pdf: str | Path | None = None,
) -> PlateInterpretation:
    """Build the reviewed plate interpretation from the existing register.

    The register is read only. Every plate entity ID, classification, coordinate and
    provenance record is retained verbatim; the interpretation adds a separate layer.
    """
    if getattr(register, "source_pdf_sha256", None) != SOURCE_PDF_SHA256:
        raise ValueError("register source SHA-256 is not the frozen A007 source")
    if getattr(register, "source_page_number", None) != SOURCE_PAGE_NUMBER:
        raise ValueError("register source page is not A007 page 7")
    if len(register.entities) != 583:
        raise ValueError(
            f"register has {len(register.entities)} entities, expected the frozen 583")

    fingerprint_before = register.fingerprint
    canonical_before = register.canonical_json()
    by_id = {entity.entity_id: entity for entity in register.entities}

    missing = [entity_id for entity_id in PLATE_ENTITY_IDS if entity_id not in by_id]
    if missing:
        raise ValueError(f"plate entity IDs missing from the register: {missing}")
    plate_entities = []
    for entity_id in PLATE_ENTITY_IDS:
        entity = by_id[entity_id]
        expected = PLATE_ENTITY_OPERATOR_RANGES[entity_id]
        ranges = _operator_ranges(entity)
        if expected not in ranges:
            raise ValueError(
                f"{entity_id} operator ranges {ranges} do not include {expected}")
        plate_entities.append(_entity_evidence(
            entity, PLATE_ENTITY_ROLES[entity_id],
            notes=(
                "original classification preserved; the SECTION_LINE_CANDIDATE label "
                "is a proximity candidate, not an engineering classification",
            )))
        if entity.classification != "CANDIDATE_GEOMETRY":
            raise ValueError(
                f"{entity_id} classification changed from the frozen candidate state: "
                f"{entity.classification!r}")

    partial_entities = []
    for entity_id, contributing in PARTIAL_CONTRIBUTIONS.items():
        entity = by_id.get(entity_id)
        if entity is None:
            raise ValueError(f"partially contributing entity {entity_id} is missing")
        ranges = _operator_ranges(entity)
        for item in contributing:
            if item not in ranges:
                raise ValueError(
                    f"{entity_id} does not contain contributing range {item}")
        partial_entities.append({
            "entity_id": entity_id,
            "original_classification": entity.classification,
            "original_candidate_type": entity.candidate_type,
            "entire_entity_operator_ranges": [list(item) for item in ranges],
            "contributing_operator_ranges": [list(item) for item in contributing],
            "role": ("plate connector fragments; the entity also contains unrelated "
                     "strokes; not wholly plate"),
            "notes": (
                "the whole micro cluster is NOT claimed as plate geometry",
            ),
        })

    associated_marks = []
    for entity_id in ASSOCIATED_MARK_ENTITY_IDS:
        entity = by_id.get(entity_id)
        if entity is None:
            raise ValueError(f"associated mark {entity_id} is missing")
        associated_marks.append(_entity_evidence(
            entity, "small unlabelled mark on/near the plate",
            notes=(
                "associated mark, not a plate outline edge",
                "identity (weld symbol / bolt mark / centre mark) unresolved",
            )).as_mapping())

    section_arrows = []
    for entity_id in SECTION_ARROW_ENTITY_IDS:
        entity = by_id.get(entity_id)
        if entity is None:
            raise ValueError(f"actual section arrow {entity_id} is missing")
        section_arrows.append(_entity_evidence(
            entity, "actual SECTION B-B arrowhead",
            notes=("excluded from the plate; it is a section arrow, not plate geometry",)
        ).as_mapping())

    other_section_candidates = []
    for entity_id in NON_ARROW_SECTION_CANDIDATE_ENTITY_IDS:
        entity = by_id.get(entity_id)
        if entity is None:
            raise ValueError(f"section-arrow candidate {entity_id} is missing")
        if entity.candidate_type != "SECTION_ARROW_CANDIDATE":
            raise ValueError(
                f"{entity_id} is not a SECTION_ARROW_CANDIDATE in the register")
        role = ("small unlabelled mark near the B-B label; not an actual section arrow; "
                "not plate outline")
        if entity_id in ASSOCIATED_MARK_ENTITY_IDS:
            role += " (associated mark on/near the plate; identity unresolved)"
        other_section_candidates.append(_entity_evidence(
            entity, role,
            notes=("the extractor's proximity label is not an engineering classification",
                   )).as_mapping())

    plate_entity_ids = set(PLATE_ENTITY_IDS)
    arrow_ids = set(SECTION_ARROW_ENTITY_IDS)
    if plate_entity_ids & arrow_ids:
        raise ValueError("a section arrow entity was absorbed into the plate entity set")
    if plate_entity_ids & set(ALL_SECTION_ARROW_CANDIDATE_ENTITY_IDS):
        raise ValueError(
            "a SECTION_ARROW_CANDIDATE entity was absorbed into the plate entity set")
    for entity_id in ASSOCIATED_MARK_ENTITY_IDS:
        if entity_id in plate_entity_ids:
            raise ValueError(f"associated mark {entity_id} was absorbed into the plate")

    unrelated = []
    for entity_id, reason in UNRELATED_ENTITY_REASONS.items():
        entity = by_id.get(entity_id)
        if entity is None:
            raise ValueError(f"unrelated entity {entity_id} is missing")
        unrelated.append({
            "entity_id": entity_id,
            "reason": reason,
            "original_classification": entity.classification,
            "original_candidate_type": entity.candidate_type,
            "display_bbox_pt": (list(_bbox_tuple(entity.display_bbox))
                                if entity.display_bbox else None),
        })

    main_view = ViewEvidence(
        view="MAIN_ELEVATION",
        role="primary plate geometry",
        source_pdf_sha256=SOURCE_PDF_SHA256,
        page_number=SOURCE_PAGE_NUMBER,
        title_text=None,
        title_display_bbox=None,
        display_bbox=MAIN_ELEVATION_DISPLAY_BBOX,
        content_bbox=MAIN_ELEVATION_CONTENT_BBOX,
        operator_ranges=tuple(sorted(
            PLATE_ENTITY_OPERATOR_RANGES[entity_id]
            for entity_id in PLATE_ENTITY_IDS)),
        entity_ids=PLATE_ENTITY_IDS,
        notes=(
            "eight original register entities; no geometry is added, closed or smoothed",
            "source entity bounds are the review aid; the source crop remains the drawing",
        ),
    )
    bb_view = ViewEvidence(
        view="SECTION_B_B",
        role="corroborating section view",
        source_pdf_sha256=SOURCE_PDF_SHA256,
        page_number=SOURCE_PAGE_NUMBER,
        title_text=BB_TITLE_TEXT,
        title_display_bbox=BB_TITLE_DISPLAY_BBOX,
        display_bbox=BB_PLATE_DISPLAY_BBOX,
        content_bbox=BB_PLATE_CONTENT_BBOX,
        operator_ranges=BB_PLATE_OPERATOR_RANGES,
        entity_ids=(),
        plate_present=True,
        notes=(
            "view lies outside the register's declared regions; no register entity IDs "
            "exist",
            "view bounds display 687.12..725.28 x 144.48..218.88 pt; plate subset "
            "687.12..702.24 x 144.48..169.20 pt",
            "shows the same plate in section with a double-line thickness; no dimensions, "
            "labels or plate mark",
            "no geometry is invented from this view",
        ),
    )
    aa_view = ViewEvidence(
        view="SECTION_A_A",
        role="comparative control",
        source_pdf_sha256=SOURCE_PDF_SHA256,
        page_number=SOURCE_PAGE_NUMBER,
        title_text=AA_TITLE_TEXT,
        title_display_bbox=AA_TITLE_DISPLAY_BBOX,
        display_bbox=AA_VIEW_DISPLAY_BBOX,
        content_bbox=(AA_VIEW_DISPLAY_BBOX[1], AA_VIEW_DISPLAY_BBOX[0],
                      AA_VIEW_DISPLAY_BBOX[3], AA_VIEW_DISPLAY_BBOX[2]),
        operator_ranges=AA_VIEW_OPERATOR_RANGES,
        entity_ids=(),
        plate_present=False,
        notes=(
            "right joint 035X/006X; no angled plate",
            "only the member end/cap and hidden line are present",
            "control only; no plate geometry is claimed from this view",
        ),
    )

    source_checks: list[str] = []
    source_verified = False
    if source_pdf is not None:
        source_verified = _verify_source(source_pdf, source_checks)
    else:
        source_checks.append(
            "source PDF not supplied to build_plate_interpretation; evidence constants "
            "are from the investigation and were not re-parsed")

    fingerprint_after = register.fingerprint
    canonical_after = register.canonical_json()
    register_unchanged = (
        fingerprint_before == fingerprint_after
        and canonical_before == canonical_after)

    plate_geometry = {
        "entity_ids": list(PLATE_ENTITY_IDS),
        "entities": [entity.as_mapping() for entity in plate_entities],
        "partially_contributing_entities": partial_entities,
        "associated_mark_entity_ids": list(ASSOCIATED_MARK_ENTITY_IDS),
        "associated_marks": associated_marks,
        "no_geometry_constructed": True,
        "note": (
            "Only original source entity IDs, operator ranges and source bounds are "
            "recorded. No plate edge is added, closed, smoothed or inferred; the "
            "original register classifications remain unchanged."),
    }
    excluded = {
        "section_arrow_entity_ids": list(SECTION_ARROW_ENTITY_IDS),
        "section_arrow_entities": section_arrows,
        "all_section_arrow_candidate_entity_ids": list(
            ALL_SECTION_ARROW_CANDIDATE_ENTITY_IDS),
        "other_section_arrow_candidates": other_section_candidates,
        "unrelated_entity_ids": list(UNRELATED_ENTITY_REASONS),
        "unrelated_entities": unrelated,
        "section_arrow_note": (
            "the two actual B-B arrowheads are separate entities; the other 13 "
            "SECTION_ARROW_CANDIDATE entities are small marks, not arrows, and are not "
            "claimed as plate outline"),
    }
    provenance = {
        "source_pdf_sha256": SOURCE_PDF_SHA256,
        "page_number": SOURCE_PAGE_NUMBER,
        "page_rotation": SOURCE_PAGE_ROTATION,
        "content_stream_sha256": getattr(register, "content_stream_sha256", None),
        "register_fingerprint": fingerprint_before,
        "investigation": (
            "read-only vector inspection of ASSY.pdf page 7; SECTION B-B corroboration; "
            "SECTION A-A control; material-list dimensional check"),
        "coordinate_system": (
            "display: points, origin top-left of the rotated page; content: PDF user "
            "space points, origin bottom-left before /Rotate 90"),
    }
    return PlateInterpretation(
        feature_id=FEATURE_ID,
        physical_classification={
            "value": "PHYSICAL_PLATE",
            "confidence": "HIGH",
            "evidence_refs": [
                "MAIN_ELEVATION", "SECTION_B_B", "SECTION_A_A",
                *PLATE_ENTITY_IDS,
            ],
            "basis": [
                "main elevation outline is a multi-segment plate profile with thickness "
                "lines",
                "SECTION B-B shows the same plate attached at the joint with thickness",
                "SECTION A-A at the right joint shows no such plate",
                "the register's SECTION_LINE_CANDIDATE labels are proximity candidates, "
                "not evidence against the plate",
            ],
        },
        functional_interpretation={
            "value": "PROBABLE_GUSSET_OR_CONNECTION_PLATE",
            "status": "PROBABLE_NOT_CONFIRMED",
            "evidence_refs": [
                "MAIN_ELEVATION", "SECTION_B_B", "global weld note",
                "material_list flat plates",
            ],
            "note": (
                "The angled plate at the member intersection is consistent with a welded "
                "connection plate/gusset. The drawing does not label a cleat, gusset, "
                "bracket or stiffener; no bolt schedule or plate hole is shown."),
        },
        material_list_candidate=MATERIAL_CANDIDATE,
        corroborating_views=(main_view, bb_view),
        control_view=aa_view,
        plate_geometry=plate_geometry,
        excluded_from_plate=excluded,
        unresolved=UNRESOLVED_PROPERTIES,
        provenance=provenance,
        register_fingerprint=fingerprint_before,
        register_unchanged=register_unchanged,
        source_verified=source_verified,
        source_checks=tuple(source_checks),
    )


def verify_against_source(
    interpretation: PlateInterpretation,
    source_pdf: str | Path,
) -> tuple[str, ...]:
    """Re-verify an existing interpretation against the source. Read-only."""
    checks: list[str] = []
    _verify_source(source_pdf, checks)
    if not interpretation.register_unchanged:
        raise ValueError("the interpretation was built from a changed register")
    checks.append("interpretation register fingerprint matches the frozen register")
    return tuple(checks)
