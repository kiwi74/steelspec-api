"""Published section rows SteelSpec uses to draw end views.

SOURCE
======
InfraBuild (Liberty Steel) "Hot Rolled and Structural Steel Products", 9th edition,
October 2019, rolled to AS/NZS 3679.1.  UB: Table 9 page 10.  UC: Table 11 page 12.
PFC: Table 15 page 15.

HOW THESE VALUES WERE OBTAINED
==============================
Read from the catalogue PDF through a web reader on 2026-11-10 (the PDF could not be
downloaded in the build environment), not typed from memory.  Each row was read twice with
the same result.  Cross-checks: 250UB31.4 -> 252 x 146 and 250UC72.9 -> 254 x 254 on
InfraBuild's own product pages (three significant figures); 200 PFC d1 = d - 2*tf.  The
reader said the table headers come out scrambled, so every row stays marked as needing a
check against the printed page (the provenance note says so and the sheets say so).

Second source, 2026-11-11: the 7th edition (April 2014; UB Table 13 p14, UC Table 15 p16, PFC
Table 19 p19), also through a web reader, gives the same values for all seven rows (its UB/UC
depths and widths are printed to three significant figures: 252, 254).  Two editions agreeing
makes a misread unlikely; a person has still not compared the rows with a printed page.

Every row goes through ``admit_section_properties``; nothing here is trusted until it is
admitted, and ``merge_section_rows`` refuses a row that conflicts with the local catalogue.
"""
from __future__ import annotations

from typing import Any, Mapping

from app.engineering_data.section_catalogue import CATALOGUE
from app.engineering_data.section_property_intake import (
    admit_section_properties,
    merge_section_rows,
)

__all__ = ["PUBLISHED_SECTION_RECORDS", "published_catalogue", "SOURCE_NAME"]

SOURCE_NAME = ("InfraBuild Hot Rolled and Structural Steel Products, 9th edition (2019), "
               "per AS/NZS 3679.1")
_URL = "https://www.infrabuild.com/wp-content/uploads/sites/8/2022/02/Hot20Rolled20Cat_Edition9_2019.pdf"
_NOTE = ("Published reference data, not read from the design drawings. Read from the PDF "
         "through a web reader (headers scrambled): to be checked against the printed page.")
_SOURCES = {key: "CATALOGUE_STATED" for key in (
    "depth_mm", "flange_width_mm", "flange_thickness_mm", "web_thickness_mm",
    "unit_weight_kg_per_m")}


def _record(designation: str, family: str, d: float, bf: float, tf: float, tw: float,
            kg: float, page: int, table: str) -> dict[str, Any]:
    return {
        "designation": designation, "family": family,
        "depth_mm": d, "flange_width_mm": bf, "flange_thickness_mm": tf,
        "web_thickness_mm": tw, "unit_weight_kg_per_m": kg,
        "provenance": {
            "catalogue_or_record": SOURCE_NAME, "source_reference": _URL,
            "source_page": page, "approval_status": "AUTHORITATIVE_CATALOGUE",
            "value_sources": dict(_SOURCES), "notes": f"{table} p{page}. {_NOTE}",
        },
    }


PUBLISHED_SECTION_RECORDS: tuple[dict[str, Any], ...] = (
    _record("150UB18.0", "UB", 155.0, 75.0, 9.5, 6.0, 18.0, 10, "Table 9"),
    _record("200UB29.8", "UB", 207.0, 134.0, 9.6, 6.3, 29.8, 10, "Table 9"),
    _record("250UB31.4", "UB", 251.6, 146.0, 8.6, 6.1, 31.4, 10, "Table 9"),
    _record("250UC72.9", "UC", 253.8, 254.0, 14.2, 8.6, 72.9, 12, "Table 11"),
    _record("200X75PFC", "PFC", 200.0, 75.0, 12.0, 6.0, 22.9, 15, "Table 15"),
    _record("230X75PFC", "PFC", 230.0, 75.0, 12.0, 6.5, 25.1, 15, "Table 15"),
    _record("250X90PFC", "PFC", 250.0, 90.0, 15.0, 8.0, 35.5, 15, "Table 15"),
)


def published_catalogue(
    base: Mapping[str, Mapping[str, Any]] | None = None,
) -> dict[str, Mapping[str, Any]]:
    """The local catalogue plus every admitted published row, as a NEW mapping.

    A row that is not ACCEPTED is left out (and nothing is inferred in its place).  A row
    that conflicts with the local catalogue raises, exactly as ``merge_section_rows`` does.
    """
    accepted: dict[str, Mapping[str, Any]] = {}
    for record in PUBLISHED_SECTION_RECORDS:
        admission = admit_section_properties(record)
        if admission.accepted and admission.designation and admission.catalogue_row:
            accepted[admission.designation] = admission.catalogue_row
    return merge_section_rows(accepted, base=CATALOGUE if base is None else base)
