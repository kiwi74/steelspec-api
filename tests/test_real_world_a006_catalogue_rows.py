"""THE THREE SOURCE-BACKED A006 CATALOGUE ROWS.

WHAT THIS PROVES
================
The A006 source drawings state the designations and dimensions below. The local catalogue now
carries exactly these three geometry rows, with NO `weight_per_metre` (the material lists state
line/piece weights, not catalogue unit weights):

    82X10PL  — PL, width 82, thickness 10
    180X10FL — FL, width 180, thickness 10
    75X5.0SHS — SHS, width 75, thickness 5.0

The captured `82x10FL` is the PL032 extraction error and is deliberately NOT a row; 230X75PFC
remains absent because its flange/web thicknesses and catalogue unit weight are unsupported.

Nothing here touches a live database, catalogue, credential or service.
"""
from __future__ import annotations

import hashlib
import json
import os

os.environ.setdefault("SUPABASE_URL", "https://a006-catalogue.test.supabase.co")
os.environ.setdefault("SUPABASE_SERVICE_ROLE_KEY", "a006-catalogue-placeholder-not-a-credential")

import pytest  # noqa: E402

import app.production_member_identities as route  # noqa: E402
from app.cad_engine.errors import GeometryValidationError  # noqa: E402
from app.cad_engine.interface import generate_geometry  # noqa: E402
from app.cad_engine.real_member_adapter import real_member_to_validated_member  # noqa: E402
from app.drawing_generator.material_list import (  # noqa: E402
    format_total_weight,
    format_unit_weight,
    material_list_row,
)
from app.engineering_data.section_catalogue import (  # noqa: E402
    CATALOGUE,
    CATALOGUE_DIGEST,
    CATALOGUE_VERSION,
    CatalogueMatcher,
)
from app.engineering_data.section_matcher import (  # noqa: E402
    RESOLUTION_EXACT,
    RESOLUTION_NONE,
    SectionMatch,
)
from tests.test_real_world_a006_pilot_review_package import _build, _schedule  # noqa: E402
from tests.test_real_world_j63e1_member_section_identity import (  # noqa: E402
    _Claims,
    _Decisions,
)

MATCHER = CatalogueMatcher()
NEW_ROWS = {
    "82X10PL": {"name": "82X10PL", "family": "PL", "width": 82.0, "thickness": 10.0},
    "180X10FL": {"name": "180X10FL", "family": "FL", "width": 180.0, "thickness": 10.0},
    "75X5.0SHS": {"name": "75X5.0SHS", "family": "SHS", "width": 75.0, "thickness": 5.0},
}


def _member_row(mark, section, length, quantity, page, drawing):
    return {
        "mark": mark, "section_name": section, "section_name_raw": section,
        "length_mm": length, "grade": "300+", "quantity": quantity,
        "review_status": "extracted", "source_page": page, "source_drawing_id": drawing,
    }


class _LocalCatalogue:
    """The official route's `resolve()` seam, answered from the LOCAL catalogue.

    `CatalogueMatcher.match()` already owns the matching algorithm; this adapter reports the
    route (EXACT vs NONE) so the route's own exact-identity check is exercised against the
    real local rows without importing the live Supabase-backed matcher.
    """

    def __init__(self):
        self.matcher = CatalogueMatcher()

    @staticmethod
    def _normalise(token):
        return "".join(str(token).split()).upper()

    def resolve(self, token):
        row = self.matcher.match(token)
        if row is None:
            return SectionMatch(drawing_token=str(token), drawing_token_raw=str(token),
                                catalogue_row=None, resolution=RESOLUTION_NONE)
        exact = self._normalise(token) == row["name"]
        return SectionMatch(drawing_token=str(token), drawing_token_raw=str(token),
                            catalogue_row=dict(row),
                            resolution=RESOLUTION_EXACT if exact else "SUFFIX_FALLBACK")


# ======================================================================================
# 1. The exact rows, and the errors deliberately left out.
# ======================================================================================
@pytest.mark.parametrize("name,row", NEW_ROWS.items())
def test_the_exact_source_backed_row_is_present(name, row):
    assert dict(CATALOGUE[name]) == row
    assert MATCHER.match(name) == row


def test_the_captured_82x10fl_error_is_not_a_catalogue_row():
    assert "82x10FL" not in CATALOGUE
    assert MATCHER.match("82x10FL") is None


def test_230x75pfc_remains_absent():
    assert "230X75PFC" not in CATALOGUE
    assert MATCHER.match("230X75PFC") is None


def test_existing_catalogue_rows_and_weights_are_unchanged():
    assert dict(CATALOGUE["250X90PFC"]) == {
        "name": "250X90PFC", "family": "PFC", "depth": 250.0,
        "flange_width": 90.0, "flange_thickness": 15.0,
        "web_thickness": 8.0, "weight_per_metre": 35.5,
    }
    assert dict(CATALOGUE["250X12FL"]) == {
        "name": "250X12FL", "family": "PL", "width": 250.0,
        "thickness": 12.0, "weight_per_metre": 23.6,
    }
    assert dict(CATALOGUE["160X10PL"]) == {
        "name": "160X10PL", "family": "PL", "width": 160.0,
        "thickness": 10.0, "weight_per_metre": 12.6,
    }
    assert dict(CATALOGUE["81X10PL"]) == {
        "name": "81X10PL", "family": "PL", "width": 81.0,
        "thickness": 10.0, "weight_per_metre": 6.4,
    }


def test_the_digest_and_version_still_follow_the_documented_recipe():
    rows = {name: dict(CATALOGUE[name]) for name in CATALOGUE}
    canonical = json.dumps(rows, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    assert hashlib.sha256(canonical.encode("utf-8")).hexdigest() == CATALOGUE_DIGEST
    assert CATALOGUE_VERSION == f"local-section-catalogue@{CATALOGUE_DIGEST[:16]}"
    assert len(CATALOGUE) == 35


# ======================================================================================
# 2. The official PL032 section-decision route.
# ======================================================================================
PROJECT_A006 = "PROJ-A006"
MEMBER_PL032 = "m-PL032"
DRAWING_054X = "d-054X"
DOCUMENT_FABS = "doc-fabs"


class _A006Store:
    """The persisted member the route addresses: PL032 on FABS drawing 054X.

    The shared J63E1 store is keyed by its own marks and has no PL032 row, so this test
    supplies the one row the route must find. The row carries the CAPTURED token
    (`82x10FL`) — the decision is scoped to that token, not to the value being proposed.
    """

    _row = {
        "id": MEMBER_PL032, "project_id": PROJECT_A006, "mark": "PL032",
        "section_name_raw": "82x10FL", "source_drawing_id": DRAWING_054X,
        "source_page": 44,
    }

    def member_decision_context_rows_for_project(self, project_id):
        return [dict(self._row)]

    def member_rows_for_project(self, project_id):
        return [{"mark": "PL032"}]

    def drawing_by_id(self, drawing_id):
        if drawing_id != DRAWING_054X:
            return None
        return {
            "id": DRAWING_054X, "drawing_set_id": "ds-a006",
            "document_id": DOCUMENT_FABS, "file_name": "FABS.pdf",
            "drawing_number": "054X", "revision": "2",
        }

    def drawing_sets_for_project(self, project_id):
        return [{"id": "ds-a006"}]

    def project_documents_for_project(self, project_id):
        return [{"id": DOCUMENT_FABS}]


def _route(body):
    return route.record_member_identity(
        PROJECT_A006, reviewer="reviewer-1", body=body,
        store=_A006Store(), catalogue=_LocalCatalogue(),
        claims=_Claims(), decisions=_Decisions(), head_revision=0, client=object(),
    )


def _body(resolved):
    return {
        "expected_revision": 0, "member_id": MEMBER_PL032,
        "member_mark": "PL032", "drawing_token": "82x10FL",
        "decision_kind": "RESOLVED_HUMAN", "resolved_section_name": resolved,
        "rationale": "read from the A006 source material list",
    }


def test_the_official_route_accepts_the_exact_82x10pl_identity():
    recorded = _route(_body("82X10PL"))
    assert recorded["resolved_section_name"] == "82X10PL"


def test_the_official_route_refuses_the_captured_82x10fl_token():
    with pytest.raises(route.MemberIdentityRefused) as error:
        _route(_body("82x10FL"))
    assert error.value.code == route.REFUSED_UNKNOWN_SECTION


# ======================================================================================
# 3. Geometry and material-list consequences.
# ======================================================================================
@pytest.mark.parametrize("mark,section,length,quantity,page,drawing", [
    ("PL032", "82X10PL", 218, 2, 44, "054X"),
    ("PL052", "180X10FL", 180, 1, 45, "055X"),
    ("CL006", "75X5.0SHS", 150, 2, 45, "055X"),
])
def test_geometry_generates_from_the_source_backed_rows(
        mark, section, length, quantity, page, drawing):
    validated = real_member_to_validated_member(
        _member_row(mark, section, length, quantity, page, drawing), MATCHER)
    geometry = generate_geometry(validated)
    assert geometry.mark == mark
    assert geometry.length_mm == length


def test_055x_still_fails_closed_for_the_missing_pfc_properties():
    with pytest.raises(GeometryValidationError):
        real_member_to_validated_member(
            _member_row("055X", "230X75PFC", 8314, 1, 45, "055X"), MATCHER)


@pytest.mark.parametrize("section,length,quantity", [
    ("82X10PL", 218, 2),
    ("180X10FL", 180, 1),
    ("75X5.0SHS", 150, 2),
])
def test_the_new_rows_have_no_catalogue_unit_weight(section, length, quantity):
    row = material_list_row(
        mark="M", section=section, grade="300+", length_mm=length, quantity=quantity,
        section_properties=MATCHER.match(section),
    )
    assert row.unit_weight_kg_per_m is None
    assert row.total_weight_kg is None
    assert format_unit_weight(row.unit_weight_kg_per_m) == "NOT STATED"
    assert format_total_weight(row.total_weight_kg) == "NOT STATED"


# ======================================================================================
# 4. The A006 schedule and pilot consequences.
# ======================================================================================
def test_the_a006_schedule_remains_complete_and_preserves_the_captured_value():
    schedule = _schedule()
    assert schedule.state == "COMPLETE"
    pl032 = next(row for row in schedule.rows if row.mark == "PL032")
    assert pl032.section == "82x10FL"              # captured, preserved
    assert pl032.approved_section == "82X10PL"     # source-backed approved identity
    merged = next(row for row in schedule.rows if row.mark == "054X")
    assert set(merged.drawing_tokens) == {"054X", "054x"}


def test_the_pilot_now_includes_the_three_additional_member_sheets(tmp_path):
    package = _build(tmp_path)
    assert package.status in ("PILOT", "INCOMPLETE", "REVIEWABLE")
    assert package.status != "READY"
    member_marks = [
        artifact.mark for artifact in package.artifacts
        if artifact.artifact_kind == "SINGLE_PART"
    ]
    assert member_marks == ["054X", "CL006", "PL032", "PL052"]
    assert package.schedule_state == "COMPLETE"
    blocked_marks = {
        item.mark for item in package.blocked_items
        if item.code == "MEMBER_SHEET_BLOCKED"
    }
    assert blocked_marks == {"055X"}
    assert any(item.code == "CONNECTION_DRAWINGS_UNSUPPORTED" for item in package.blocked_items)
    assert any(item.code == "FABRICATION_READY_NOT_CLAIMED" for item in package.blocked_items)
