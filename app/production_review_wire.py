"""
E2E-001A — THE WIRE FORM OF A PRODUCTION REVIEW.

WHAT THIS MODULE IS

The JSON rendering of the composition `app.production_connection_review.build_workflow_review`
already produces. It is the data twin of `app.review_ui.render.render_workflow_review_page`:
the same `WorkflowReview`, the same values, rendered as data rather than as markup.

WHY IT IS A MODULE OF ITS OWN

Because of a boundary J25 drew and this milestone must not weaken. The HTTP layer composes
nothing and names nothing below the route: `tests/test_real_world_j25_connection_review_surface.py`
proves that the ONLY names `app/main.py` takes from `app.cad_engine` are 7AJ's refusal
TYPES, and that a second cad_engine import — of a builder, a state, or a vocabulary — is
refused there. Naming an answer type in `main.py` would be exactly that second import.

So the route imports this module and this module owns the rendering, the same way
`app/production_connection_review` owns the composition the page route calls. Nothing here
is an authority: it decides nothing, validates nothing, refuses nothing, reads nothing and
writes nothing. Every value it emits is one the composition already produced, copied
field for field.

THE ONE THING IT ADDS

`answer_payload` — a DESCRIPTION of the `answer` payload each answer type carries, keyed
by the contract's own constants from `app/cad_engine/exception_resolution.py`, whose
comments beside those constants are its only source. It exists because a native client
must build a payload to submit a resolution and cannot read a Python comment. It is a
description and never a gate: the resolution contract remains the only thing that decides
whether an answer stands, so a client that ignores this and sends something else is
refused by that contract rather than corrected here. An answer type absent from the table
is reported as `UNKNOWN` rather than guessed at, and a client that cannot build a payload
must not send one.

WHAT IT DOES NOT DO

It takes no claim, records no revision, opens no review, generates no artifact, reads no
working directory and calls no model. `ARTIFACT_WORKING_DIR` is not mentioned and not
read anywhere in this file.
"""
from __future__ import annotations

from typing import Any, Iterable

from app.production_coordinate_frames import not_read_frame_wire
from app.cad_engine.exception_resolution import (
    ANSWER_ACKNOWLEDGMENT,
    ANSWER_APPROVE_REVIEW,
    ANSWER_ATTACHMENT_PLACEMENT_VALUE,
    ANSWER_ATTACHMENTS_VALUE,
    ANSWER_AUTOMATION_CONFIRMATION,
    ANSWER_BOLT_CALLOUT_VALUE,
    ANSWER_COMPONENT_PLACEMENTS_VALUE,
    ANSWER_CONFIRMED_FIELDS,
    ANSWER_CONNECTION_IDENTITY,
    ANSWER_FIELD_DECISION,
    ANSWER_HOLES_VALUE,
    ANSWER_LOCATION_VALUE,
    ANSWER_MATERIAL_VALUE,
    ANSWER_MEMBER_POSITION_ATTACHMENTS,
    ANSWER_MEMBER_REVIEW_VALUES,
    ANSWER_MEMBER_SELECTION,
    ANSWER_CONNECTION_TYPE_VALUE,
    ANSWER_WELDED_JOINT_VALUE,
    ANSWER_PLATE_VALUE,
    ANSWER_POSITION_VALUE,
)

__all__ = ["workflow_wire", "PAYLOAD_SHAPES", "ANSWER_PAYLOAD_NOTES"]

#: What an `answer` payload for each answer type is, taken from that type's own comment in
#: `app/cad_engine/exception_resolution.py`. A type absent from this table is described as
#: UNKNOWN rather than guessed at.
PAYLOAD_SHAPES: dict[str, tuple[str, tuple[str, ...]]] = {
    ANSWER_APPROVE_REVIEW: ("none", ()),
    ANSWER_AUTOMATION_CONFIRMATION: ("none", ()),
    ANSWER_ACKNOWLEDGMENT: ("text", ()),
    # M67H — one safe filename segment: a leading letter/digit, then letters, digits,
    # '.', '_', ':' or '-', at most 200 characters. No '/', '\', whitespace or '..'.
    ANSWER_CONNECTION_IDENTITY: (
        "text (one safe identifier segment: [A-Za-z0-9][A-Za-z0-9._:-]{0,199})", ()),
    ANSWER_CONNECTION_TYPE_VALUE: ("text", ()),
    # M49 — the complete reviewed welded T-joint mapping. Nested plate/placement objects and
    # the per-field provenance mapping are part of the payload.
    ANSWER_WELDED_JOINT_VALUE: (
        "mapping",
        (
            "connection_type", "joint_type", "base_plate", "web_plate",
            "base_mating_surface", "web_mating_surface", "weld_side", "weld_type",
            "weld_size_mm", "size_basis", "fillet_angle_deg", "run_start_x_mm",
            "run_end_x_mm", "provenance",
        ),
    ),
    ANSWER_POSITION_VALUE: ("text", ()),
    ANSWER_MATERIAL_VALUE: ("text", ()),
    ANSWER_MEMBER_SELECTION: ("texts", ()),
    ANSWER_CONFIRMED_FIELDS: ("texts", ()),
    ANSWER_PLATE_VALUE: (
        "mapping",
        ("type", "thickness_mm", "width_mm", "depth_mm", "plate_orientation"),
    ),
    ANSWER_HOLES_VALUE: (
        "mapping", ("quantity", "diameter_mm", "spacings", "centres", "source_binding")),
    # M5A — one reviewed BOLT CALL-OUT: the literal call-out, its values, its verbatim grade
    # token, and the declared source address. It is evidence, never hardware.
    ANSWER_BOLT_CALLOUT_VALUE: (
        "mapping",
        ("source_callout", "quantity", "nominal_size", "grade_token", "source_binding"),
    ),
    # M8B — the reviewed component placements for ONE assembly. One entry per occurrence;
    # project/revision/reviewer/decision id and placement provenance are SERVER-owned.
    ANSWER_COMPONENT_PLACEMENTS_VALUE: (
        "mapping",
        ("assembly_id", "components"),
    ),
    # STAGE 7J-E: `frame_id` is required by the authoritative binder at /resolve, and its value
    # must be the CURRENT declared frame's id (see ANSWER_PAYLOAD_NOTES and coordinate_frame).
    ANSWER_LOCATION_VALUE: (
        "mapping",
        ("x", "y", "z", "rotation_x", "rotation_y", "rotation_z", "frame_id"),
    ),
    ANSWER_ATTACHMENTS_VALUE: ("attachments", ("member_mark", "surface_reference")),
    # M59 — one placement object per connected member. The offset is a vector from the
    # member's resolved attachment-face centroid to the connection plate's local origin;
    # the rotation is the connection reference frame's orientation. Both use the existing
    # millimetre/degree, right-handed cq.Location convention.
    ANSWER_ATTACHMENT_PLACEMENT_VALUE: (
        "attachment_placements",
        (
            "member_mark", "surface_reference", "plate_face_reference", "frame_id",
            "offset_mm", "rotation_deg", "source_citation",
        ),
    ),
    ANSWER_MEMBER_POSITION_ATTACHMENTS: (
        "member_position_attachments",
        ("marks", "position", "attachments"),
    ),
    ANSWER_FIELD_DECISION: ("field_decision", ("field", "action", "value")),
    # MVP member review. Its kind is its OWN, not "mapping": this mapping's keys are the
    # connection's MEMBER MARKS (an open set, not a fixed vocabulary), so it is the two
    # fields describing each ENTRY that this table can state. `length_mm` is the value the
    # reviewer supplies; `status` is the one member state this answer records.
    ANSWER_MEMBER_REVIEW_VALUES: ("member_review_values", ("status", "length_mm")),
}


#: What a client must know to build a VALID payload — units, and the frame rule — for the answer
#: types where a shape alone is not enough. Keys match `PAYLOAD_SHAPES`. DESCRIPTIVE ONLY: this
#: module validates nothing, and the authority remains the binder at /resolve.
ANSWER_PAYLOAD_NOTES: dict[str, dict[str, Any]] = {
    ANSWER_PLATE_VALUE: {
        "optional_fields": {
            "plate_mark": (
                "the connection plate's own piece mark, ONLY where the source drawing states it. "
                "Never inferred from plate dimensions, section sizes, proximity or geometry."
            ),
            "hole_pattern_owner_mark": (
                "the piece mark of the part that receives the connection's hole pattern, ONLY "
                "where the source drawing states it. Never inferred from plate dimensions or an "
                "existing plate-joint decision."
            ),
            "plate_orientation": (
                "FACE — the identified plate is mounted perpendicular to the connection axis, "
                "its broad face against the member end. It requires plate_mark and the "
                "resolution's own source evidence. Omit it for the existing longitudinal "
                "flat-bar build; the longitudinal case is the ABSENT value, never a second "
                "spelling."
            ),
        },
        "evidence": (
            "a supplied plate_mark, hole_pattern_owner_mark or plate_orientation requires the "
            "resolution's own source evidence text; an answer that states any of them without "
            "evidence is refused."
        ),
    },
    ANSWER_ATTACHMENT_PLACEMENT_VALUE: {
        "units": {
            "offset_mm": "millimetres",
            "rotation_deg": "degrees",
        },
        "rotation_convention": (
            "right-handed cq.Location(x, y, z, rotation_x, rotation_y, rotation_z): the "
            "rotation is about the connection reference origin, before translation — the "
            "same convention MemberPlacement and ConnectionLocation use."
        ),
        "anchor": (
            "offset_mm is measured FROM the resolved member attachment face's area centroid "
            "TO the connection plate's local origin, in the project frame's axes."
        ),
        "plate_face_reference": "LO or HI — the connection plate interface face.",
        "frame_id": (
            "the project's ONE declared coordinate frame. It must be the frame in force at "
            "submission; all placements in the answer must name the same frame."
        ),
        "optional_fields": {
            "source_page": "the source page the reviewer read, when stated.",
            "source_document_sha256": "the exact source document hash, when known.",
        },
        "evidence": (
            "the HumanResolution's own evidence text is required, and every placement must "
            "carry its source_citation. No offset is defaulted to zero, no member-centre "
            "placement is assumed, and no orientation is inferred."
        ),
    },
    ANSWER_HOLES_VALUE: {
        "optional_fields": {
            "centres": (
                "the reviewed hole placement as [along_length_mm, along_width_mm] pairs in the "
                "plate's own drawing axes. Supply ONLY where the drawing's dimension chain "
                "locates the holes, with the resolution's own source evidence; a reviewed "
                "centre set is authoritative and a contradictory spacing is refused."
            ),
            "source_binding": (
                "the DECLARED source address for a located feature, as one JSON object: "
                "document_sha256, drawing_id, page_number, detail_reference, quantity, "
                "diameter_mm, centres, chain_along_length_mm, chain_along_width_mm, "
                "plate_along_length_mm, plate_along_width_mm, plus the literal source_callout "
                "(what the drawing prints, e.g. '4 X 22') and optionally drawing_number, "
                "revision and datum_origin. REQUIRED whenever centres are supplied. The server "
                "checks that the declared address equals the connection's recorded extraction "
                "address and document hash, and that the declared chains close on the reviewed "
                "plate and place the declared centres. It does NOT verify the diameter, "
                "centres or callout against the drawing: those remain the reviewer's "
                "interpretation, not an independent machine verification."
            ),
        },
        "evidence": (
            "a supplied centres set requires the resolution's own source evidence text; an "
            "answer that states centres without evidence is refused."
        ),
    },
    ANSWER_WELDED_JOINT_VALUE: {
        "nested": {
            "base_plate": (
                "mark, length_x_mm, width_y_mm, thickness_z_mm and placement "
                "(x_mm, y_mm, z_mm, rotation_x_deg, rotation_y_deg, rotation_z_deg)."
            ),
            "web_plate": "the same fields as base_plate.",
            "provenance": (
                "a mapping of every required welded-joint field to HUMAN_REVIEWED or "
                "HUMAN_SUPPLEMENTED. AI_EXTRACTED is refused; the captured weld descriptor "
                "never fills a missing reviewed value."
            ),
        },
        "topology": (
            "supported: T_JOINT_90, two axis-aligned rectangular plates, one continuous "
            "equal-leg 45-degree FILLET weld, weld_side WEB_POSITIVE_Y or WEB_NEGATIVE_Y, "
            "size_basis LEG or THROAT, explicit run. The dedicated welded dispatcher "
            "validates the geometry; WELDED never falls through to END_PLATE."
        ),
        "alternative_topology": (
            "SHS_PFC_TEE: connection_type WELDED, joint_type SHS_PFC_TEE, "
            "shs_member_mark, pfc_member_mark, weld_type FILLET, weld_size_mm, "
            "size_basis LEG/THROAT, fillet_angle_deg 45, weld_root_start_mm and "
            "weld_root_end_mm as project-frame [x, y, z] points, shs_leg_direction and "
            "pfc_leg_direction as unit [x, y, z] directions from the root along each "
            "mating face, and provenance. The actual SHS/PFC section solids come from the "
            "project member rows/placements; no plate fields are used."
        ),
        "evidence": (
            "the resolution's own evidence text carries the supporting source; the captured "
            "weld reading is preserved separately and is never a substitute for a missing "
            "reviewed field."
        ),
    },
    ANSWER_LOCATION_VALUE: {
        "units": {
            "x": "mm", "y": "mm", "z": "mm",
            "rotation_x": "degrees", "rotation_y": "degrees", "rotation_z": "degrees",
        },
        "frame_id": (
            "the id of the project's CURRENT declared coordinate frame; it must equal "
            "`coordinate_frame.frame_id` from this response. A frame that changed since the page "
            "was shown is REFUSED (409 RESOLUTION_REFUSED_LOCATION_FRAME) — refresh the review and "
            "resubmit the newly current frame_id explicitly; the server never substitutes a frame."
        ),
    },
}


def _task_wire(task) -> dict[str, Any]:
    """One task as data. Every field is one the rendered review page already shows."""
    kind, fields = PAYLOAD_SHAPES.get(task.answer_type, ("UNKNOWN", ()))
    return {
        "task_id": task.task_id,
        "task_type": task.task_type,
        "title": task.title,
        "description": task.description,
        "field": task.field,
        "required": task.required,
        "resolved": task.resolved,
        "current_value": task.current_value,
        "allowed_options": list(task.allowed_options),
        "evidence_requirement": task.evidence_requirement,
        "resolution_value": task.resolution_value,
        "resolution_evidence": task.resolution_evidence,
        "answer_type": task.answer_type,
        "answer_payload": {
            "kind": kind,
            "fields": list(fields),
            **({"notes": ANSWER_PAYLOAD_NOTES[task.answer_type]}
               if task.answer_type in ANSWER_PAYLOAD_NOTES else {}),
        },
    }


def _finding_wire(finding) -> dict[str, Any]:
    """One blocker or warning, verbatim — the contract's own code, title and message."""
    return {
        "code": finding.code,
        "title": finding.title,
        "message": finding.message,
        "severity": finding.severity,
        "severity_label": finding.severity_label,
        "field": finding.field,
        "task_type": finding.task_type,
    }


def _connection_wire(item) -> dict[str, Any]:
    """One connection's review as data: identity, decision, evidence, tasks, output."""
    identity = item.identity
    return {
        "package_id": identity.package_id,
        "connection_id": identity.connection_id,
        "display_reference": identity.display_reference,
        "decision": item.decision,
        "decision_label": item.decision_label,
        "summary": item.summary,
        "attention": {
            "requires_attention": item.attention.requires_attention,
            "label": item.attention.label,
        },
        "blockers": [_finding_wire(finding) for finding in item.blockers],
        "warnings": [_finding_wire(finding) for finding in item.warnings],
        "evidence": {
            "source_drawing_id": item.evidence.source_drawing_id,
            "drawing_number": item.evidence.drawing_number,
            "source_page": item.evidence.source_page,
            "detail_reference": item.evidence.detail_reference,
            "grid_reference": item.evidence.grid_reference,
            "evidence_text": item.evidence.evidence_text,
        },
        "extracted": {
            "member_references": list(item.extracted.member_references),
            "bolt_readings": list(item.extracted.bolt_readings),
            "plate_readings": list(item.extracted.plate_readings),
            "weld_readings": list(item.extracted.weld_readings),
            "malformed_readings": list(item.extracted.malformed_readings),
            "unrecognised_readings": list(item.extracted.unrecognised_readings),
            "connection_type": item.extracted.connection_type,
            "confidence": item.extracted.confidence,
            "material": item.extracted.material,
        },
        "provenance": [
            {
                "field": record.field,
                "provenance": record.provenance,
                "provenance_label": record.provenance_label,
            }
            for record in item.provenance
        ],
        "tasks": [_task_wire(task) for task in item.tasks],
        "actions": [{"action": a.action, "label": a.label} for a in item.actions],
        "output": {
            "output_status": item.output.output_status,
            "output_label": item.output.output_label,
            "verification_status": item.output.verification_status,
            "verification_label": item.output.verification_label,
            "generated_files": list(item.output.generated_files),
        },
    }


def workflow_wire(review, *, documents: Iterable[dict] = (),
                  coordinate_frame: Mapping[str, Any] | None = None,
                  page_captures: Mapping[str, Any] | None = None,
                  members: Iterable[Mapping[str, Any]] = ()) -> dict[str, Any]:
    """The whole review as data, from the composition the page route already renders.

    `revision` is the revision the store HAS RECORDED — the same value `POST /open`
    reports and the value a client must send back as `expected_revision`. It is read from
    the persisted chain and never recomputed, and a project with nothing recorded reports
    0 with `revision_recorded` false, so a client can tell "not opened yet" from
    "opened at 0".

    A reconstruction that REFUSED is reported as that refusal, in the composition's own
    `refusal_code`/`refusal_detail`, so a client is never handed an empty review in place
    of a refused one.
    """
    view = review.view if review.view is not None else review.persisted_view
    recorded = tuple(review.persisted_revisions)

    payload: dict[str, Any] = {
        "project_id": review.project_id,
        # E2E-002G — the project's source documents and whether each carries readings, so a
        # client can be TOLD which document a review is about instead of the reconstruction
        # having to choose. Rendered, not decided: the list is composed by the caller from
        # the project's own rows, and a document with no readings is stated as such rather
        # than omitted.
        "documents": [
            {
                "document_id": document.get("document_id"),
                "file_name": document.get("file_name"),
                "has_readings": bool(document.get("has_readings")),
            }
            for document in documents
        ],
        # N1 — the member context the section-identity action addresses, one entry per
        # MEMBER MARK this review's connections reference. `member_id` is the row the
        # reconstruction selected and the only row a decision may name; a client display
        # uses the mark/section and never the id. The caller composes this from the
        # reconstruction's own rows; this function invents none.
        "members": [dict(member) for member in members],
        # STAGE 7J-E — THE FRAME IN FORCE, so a client can build a valid location answer. The
        # caller reads it (it is project-scoped and authorized exactly as this response is); this
        # function invents none. A caller that did not ask reports NOT_READ rather than a claim.
        "coordinate_frame": (
            dict(coordinate_frame) if coordinate_frame is not None else not_read_frame_wire()
        ),
        "revision": max(recorded) if recorded else 0,
        "revision_recorded": bool(recorded),
        "recorded_revisions": list(recorded),
        # L29 — the RECORDED band's evidence runs, next to (never instead of) the
        # reconstruction's `capture_runs`. Two identities, two bands: `revision` is the
        # recorded head and `recorded_evidence_run_ids` is what THAT revision was built
        # from, while `capture_runs` is what the current projection read.
        "recorded_evidence_run_ids": list(review.recorded_evidence_run_ids),
        # M67H — the RECORDED head's review instance and durable artifact references.
        # `getattr` because existing tests compose a duck-typed double. An empty list
        # means the recorded revision carries no reference; it is never filled from
        # `generated_files` or the project's last-write pointer.
        "review_instance_id": getattr(review, "review_instance_id", None),
        "recorded_artifact_references": list(
            getattr(review, "recorded_artifact_references", ())),
        "persisted_code": review.persisted_code,
        "refusal_code": review.refusal_code,
        "refusal_detail": review.refusal_detail,
        "identity": [list(pair) for pair in review.identity],
        "coverage": [list(pair) for pair in review.coverage],
        "capture_runs": list(review.capture_runs),
        # STAGE 3 — the source-evidence quality of every extracted value the review presents,
        # one entry per (connection, field). The composition already made these rows; this is the
        # SAME tuple the HTML page prints, so the two surfaces cannot describe a status two ways.
        # The keys are the stable addresses: the review package id and the field name. A value
        # nobody has compared arrives as NOT_EVALUATED — never as a verification, and never
        # omitted because its address was missing.
        "evidence_quality": [
            {
                "review_package_id": package_id,
                "field": field,
                "status": status,
                "qualification": qualification,
                # STAGE 4F — the diagnostic, separate from the status: "" for a compared value.
                "reason": reason,
            }
            for package_id, field, status, qualification, reason in review.evidence_quality
        ],
        # STAGE 4C — the MEMBER-addressed evidence, the same rows the HTML page prints. Its own
        # block, keyed by the member's OWN mark: a member's status is not a connection's, and the
        # two addresses are never interchangeable.
        "member_evidence": [
            {
                "mark": mark,
                "field": field,
                "status": status,
                "qualification": qualification,
                "reason": reason,
            }
            for mark, field, status, qualification, reason in review.member_evidence
        ],
        "limitations": [list(triple) for triple in review.limitations],
        "project_status": view.project_status if view is not None else None,
        "status_label": view.status_label if view is not None else None,
        "summary": view.summary if view is not None else None,
        "counts": (
            {
                "review": view.counts.review,
                "verified": view.counts.verified,
                "auto": view.counts.auto,
                "confirmation": view.counts.confirmation,
                "blocked": view.counts.blocked,
            }
            if view is not None
            else None
        ),
        "actions": (
            [{"action": a.action, "label": a.label} for a in view.actions]
            if view is not None
            else []
        ),
        "connections": (
            [_connection_wire(item) for item in view.review_items]
            + [_connection_wire(item) for item in view.completed_items]
        )
        if view is not None
        else [],
    }
    # The per-page capture identity of the document this read is scoped to. It is added
    # only for a document-scoped request: an unscoped review has no one document whose
    # pages it could honestly state. The values are the recorded capture's own; a page
    # whose capture is absent is simply not in the list.
    if page_captures is not None:
        payload["page_captures"] = dict(page_captures)
    return payload
