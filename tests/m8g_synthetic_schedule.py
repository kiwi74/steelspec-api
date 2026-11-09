"""M8G test helper — an EXPLICIT synthetic authoritative assembly schedule.

This is a TEST-ONLY membership source. Production never receives a schedule from a request:
`production_review_resolution` always composes it from the project's recorded evidence. The
helper exists so the clearly-labelled synthetic M8D–M8F route fixtures can satisfy the same
binding rule the real evidence must satisfy.
"""
from __future__ import annotations

from app.cad_engine.assembly_schedule import (
    ASSEMBLY_SCHEDULE_COMPLETE,
    ASSEMBLY_SCHEDULE_EMPTY,
    AssemblySchedule,
    AssemblyScheduleRow,
)


def synthetic_schedule(
    reference: str,
    marks,
    *,
    quantities: dict[str, int] | None = None,
) -> AssemblySchedule:
    quantities = dict(quantities or {})
    rows = tuple(
        AssemblyScheduleRow(
            mark=mark, section="SYNTHETIC-SECTION", length_mm=1.0,
            quantity=quantities.get(mark, 1), grade="SYNTHETIC",
            membership_state="EXPLICIT", membership_reason="EXPLICIT_STATEMENT",
            stated_assemblies=(reference,), statements=(), conflicts=(),
            unit_weight_kg_per_m=None, total_weight_kg=None,
        )
        for mark in marks
    )
    return AssemblySchedule(
        assembly_reference=reference, rows=rows,
        state=ASSEMBLY_SCHEDULE_COMPLETE)


def schedule_provider(mapping: dict[str, object]):
    """A drop-in replacement for `assembly_schedule_for_project`.

    A reference not in `mapping` is an EMPTY assembly — exactly the production answer for an
    assembly the project's evidence never states.
    """
    def provider(project_id, reference, *, repository=None, **kwargs):
        return mapping.get(reference) or AssemblySchedule(
            assembly_reference=reference, rows=(), state=ASSEMBLY_SCHEDULE_EMPTY)

    return provider
