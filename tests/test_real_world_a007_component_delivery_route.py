"""A007 COMPONENT-DRAWING DELIVERY — the REAL production route.

WHAT THIS PROVES
================
`GET /production/review/{project_id}/component-drawings/{mark}` serves ONE of the four
verified A007 envelope components (PL013, PL022, PL026, PL027) as a deterministic ZIP
holding the component PDF and a component manifest. The source identity is resolved from
the project's OWN recorded document/page and must equal the module-pinned A007 source
(document A007, revision 2, page 7, SHA-256 ae5a…e93c14). A caller names only a mark, a
document and a page; no hash, section, length, quantity or assembly is accepted.

PL038 is refused before any solid or title-block quantity exists (its quantity is not
settled: A007 p7 says 2, the two component sheets say 1 + 1). Unknown marks are refused.
The delivered artifact carries INCOMPLETE status, the 22 mm vs 14 mm hole-note conflict,
and no hole/pattern/release claim. The existing shop-drawing ZIPs are untouched.

WHAT THIS DOES NOT PROVE
========================
No dimensional, geometric or engineering verification. The existing single-part check is
identity/disclosure TEXT PRESENCE only. Source-byte identity is a separate observation
(MATCH or an explicit non-match), never authenticity. engineering_approved = False,
fabrication_ready = False, project_wide_acceptance = False.
"""
from __future__ import annotations

import hashlib
import io
import json
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest

from tests import production_review_auth as auth
from tests.test_real_world_production_shop_drawing_package import (
    OTHER,
    OWNER,
    PROJECT_ROW,
    _client,
)
from tests.test_real_world_schedule_scope_package import (  # noqa: E402
    ASSY_DOCUMENT_ID,
    ASSY_PAGE,
    _NoCatalogue,
    _SOURCE_PDF,
    _store,
    _stored_members,
    _unavailable_reader,
)
from app.production_assembly_schedule import NO_DECISIONS  # noqa: E402

PROJECT = PROJECT_ROW["id"]
ASSEMBLY = "A007"
ROUTE = f"/production/review/{PROJECT}/component-drawings"
SHOP_DRAWINGS_ROUTE = f"/production/review/{PROJECT}/shop-drawings"

from tests.source_paths import sarsfield_path

ASSY_PDF_SHA256 = "ae5a9891062d1553b4157cc0c7f183886ff5ff386b838ad54de397a58ee93c14"
ASSY_PDF = sarsfield_path("ASSY.pdf")

#: mark -> (section, width, thickness, length, quantity)
EXPECTED = {
    "PL013": ("75X12FL", 75.0, 12.0, 200.0, 2),
    "PL022": ("68X10PL", 68.0, 10.0, 175.0, 2),
    "PL026": ("90X6FL", 90.0, 6.0, 247.0, 2),
    "PL027": ("180X6FL", 180.0, 6.0, 246.0, 1),
}
MARKS = tuple(sorted(EXPECTED))

NOTE_HOLES = ("HOLE EVIDENCE NOT ESTABLISHED — HOLES NOT DRAWN; OMITTED FEATURES ARE "
              "NOT ABSENT FEATURES.")


def _pinned_reader(storage_path):
    """The real pinned ASSY bytes the fixture document row records."""
    if storage_path.endswith("ASSY.pdf"):
        return ASSY_PDF.read_bytes()
    raise OSError(f"no pinned source at {storage_path!r}")


@pytest.fixture()
def component_route(monkeypatch):
    """The real application under synthetic auth, with the project store doubled."""
    if not ASSY_PDF.is_file():
        pytest.skip(
            f"the pinned ASSY source PDF is required for a verified component "
            f"delivery; absent at {ASSY_PDF}")
    with auth.synthetic_production() as namespace:
        import app.production_shop_drawing_package as package_module

        tokens = auth.install(monkeypatch, namespace)
        store = _store()
        monkeypatch.setattr(package_module, "default_repository", lambda: store)
        monkeypatch.setattr(
            package_module, "default_section_matcher", lambda: _NoCatalogue())
        monkeypatch.setattr(
            package_module, "default_decisions_for_project",
            lambda project_id: NO_DECISIONS)
        monkeypatch.setattr(
            package_module, "default_source_reader", _pinned_reader)
        yield SimpleNamespace(
            main=namespace.main,
            package=package_module,
            tokens=tokens,
            store=store,
            client=lambda row=PROJECT_ROW, user=OWNER: _client(
                namespace.main, tokens, row, user),
        )


def _params(**overrides):
    params = {"document_id": ASSY_DOCUMENT_ID, "page": str(ASSY_PAGE)}
    params.update(overrides)
    return {key: value for key, value in params.items() if value is not None}


def _archive(response):
    return zipfile.ZipFile(io.BytesIO(response.content))


def _manifest(response):
    return json.loads(_archive(response).read(
        f"{_mark_of(response)}-component-manifest.json"))


def _mark_of(response):
    return response.headers["content-disposition"].split('"')[1].split("-")[0]


def _pdf_bytes(response):
    return _archive(response).read(f"{_mark_of(response)}-component.pdf")


def _pdf_text(pdf_bytes):
    from pypdf import PdfReader

    return " ".join(" ".join((page.extract_text() or "").split())
                    for page in PdfReader(io.BytesIO(pdf_bytes)).pages)


def _curve_operators(pdf_bytes):
    from pypdf import PdfReader

    count = 0
    for page in PdfReader(io.BytesIO(pdf_bytes)).pages:
        data = page.get_contents().get_data().decode("latin-1")
        for line in data.splitlines():
            if line.strip() in ("c", "v", "y"):
                count += 1
    return count


def _refusal(response):
    return response.json()["detail"]["refusal"]


def _get(component_route, mark, params=None):
    return component_route.client().get(
        f"{ROUTE}/{mark}", params=_params() if params is None else params)


# ======================================================================================
# 1. EACH VERIFIED COMPONENT IS RETRIEVABLE, WITH ITS OWN ARTIFACT IDENTITY.
# ======================================================================================
class TestEachComponentIsRetrievable:
    @pytest.mark.parametrize("mark", MARKS)
    def test_the_route_returns_the_component_zip(self, component_route, mark):
        response = _get(component_route, mark)
        assert response.status_code == 200, response.text
        assert response.headers["content-type"] == "application/zip"
        assert f"{mark}-component.zip" in response.headers["content-disposition"]
        assert response.headers["cache-control"] == "private, no-store"
        assert response.headers["x-content-type-options"] == "nosniff"
        names = set(_archive(response).namelist())
        assert names == {
            f"{mark}-component.pdf",
            f"{mark}-component-manifest.json",
        }

    @pytest.mark.parametrize("mark", MARKS)
    def test_the_pdf_matches_the_recorded_artifact_hash(self, component_route, mark):
        response = _get(component_route, mark)
        pdf_bytes = _pdf_bytes(response)
        manifest = _manifest(response)
        entry = manifest["artifacts"][0]
        assert entry["filename"] == f"{mark}-component.pdf"
        assert entry["artifact_kind"] == "SINGLE_PART"
        assert entry["mark"] == mark
        assert hashlib.sha256(pdf_bytes).hexdigest() == entry["sha256"]

    @pytest.mark.parametrize("mark", MARKS)
    def test_the_manifest_binds_the_server_source_identity(self, component_route, mark):
        section, width, thickness, length, quantity = EXPECTED[mark]
        manifest = _manifest(_get(component_route, mark))
        assert manifest["schema"] == "steelspec-production-component-drawing-1"
        assert manifest["status"] == "INCOMPLETE"
        assert manifest["assembly_reference"] == ASSEMBLY
        assert manifest["component"] == {
            "mark": mark,
            "section": section,
            "grade": "300+",
            "length_mm": length,
            "quantity": quantity,
            "width_mm": width,
            "thickness_mm": thickness,
            "drawing_number": f"A007-{mark}",
            "revision": "A",
        }
        source = manifest["source"]
        assert source["document_id"] == ASSY_DOCUMENT_ID
        assert source["content_sha256"] == ASSY_PDF_SHA256
        assert source["drawing_number"] == "A007"
        assert source["revision"] == "2"
        assert source["page_number"] == ASSY_PAGE
        assert source["page_count"] == 7
        assert manifest["project_wide"]["acceptance"] is False

    @pytest.mark.parametrize("mark", MARKS)
    def test_the_pdf_prints_the_verified_identity(self, component_route, mark):
        section, width, thickness, length, quantity = EXPECTED[mark]
        text = _pdf_text(_pdf_bytes(_get(component_route, mark)))
        for fragment in (
            f"MARK {mark}", f"SECTION {section}", f"LENGTH {length:g} mm",
            f"QTY {quantity}", "MATERIAL 300+",
            f"PLATE: {width:g} × {length:g} × {thickness:g} mm",
            "Sarsfield ASSY", "drawing A007", "rev 2", "page 7",
            "SOURCE SHA-256", ASSY_PDF_SHA256,
            f"DRAWING NO. A007-{mark}",
        ):
            assert fragment in text, (mark, fragment)


# ======================================================================================
# 2. INCOMPLETE STATUS AND THE HOLE CONFLICT REACH BOTH ARTIFACTS.
# ======================================================================================
class TestIncompleteStatus:
    @pytest.mark.parametrize("mark", MARKS)
    def test_the_manifest_states_incomplete_and_the_conflict(self, component_route, mark):
        manifest = _manifest(_get(component_route, mark))
        assert manifest["status"] == "INCOMPLETE"
        assert manifest["incomplete"]["holes_drawn"] is False
        assert manifest["incomplete"]["hole_diameter_chosen"] is False
        assert manifest["incomplete"]["notes"][0] == NOTE_HOLES
        assert "NOT RECONCILED" in manifest["incomplete"]["notes"][1]
        assert "NO DIAMETER CHOSEN" in manifest["incomplete"]["notes"][1]
        assert manifest["verification"]["status"] == "IDENTITY_TEXT_PRESENT"
        assert manifest["verification"]["geometry_verified"] is False
        assert manifest["verification"]["dimensional_verification"] == "NOT_PERFORMED"
        codes = {item["code"] for item in manifest["blocked_items"]}
        assert "HOLES_NOT_ESTABLISHED" in codes
        assert "HOLE_NOTE_CONFLICT" in codes
        assert "ENGINEERING_VERIFICATION_NOT_PERFORMED" in codes
        assert "FABRICATION_READY_NOT_CLAIMED" in codes
        flags = manifest["status_flags"]
        assert flags["engineering_approved"] is False
        assert flags["fabrication_ready"] is False
        assert flags["project_wide_acceptance"] is False

    @pytest.mark.parametrize("mark", MARKS)
    def test_the_pdf_discloses_incomplete_and_the_hole_conflict(self, component_route, mark):
        pdf_bytes = _pdf_bytes(_get(component_route, mark))
        text = _pdf_text(pdf_bytes)
        assert NOTE_HOLES in text
        assert "A007 p7: 22 mm HOLES;" in text
        assert "006X p6: 14 mm" in text
        assert "NOT RECONCILED" in text and "NO DIAMETER CHOSEN" in text
        assert "PLATE — HOLES NOT DRAWN" in text
        assert "INCOMPLETE — HOLES NOT DRAWN" in text
        assert "NOT AN APPROVED FABRICATION DRAWING" in text
        assert "weld, contact or 3D placement is claimed" in text
        assert "ENGINEERING APPROVAL AND FABRICATION READINESS ARE NOT GRANTED" in text
        assert "OMITTED FEATURES ARE NOT ABSENT FEATURES" in text
        assert "PL038 QTY 2 vs 1+1" in text and "NOT SETTLED" in text
        for forbidden in ("HOLES:", "PATTERN:", "Ø", "REVIEWED NO_HOLES",
                          "PACKAGE STATUS READY", "7AG VERIFIED",
                          "ENGINEERING APPROVED", "FABRICATION READY",
                          "SOURCE BYTES AUTHENTICATED"):
            assert forbidden not in text, (mark, forbidden)
        assert _curve_operators(pdf_bytes) == 0


# ======================================================================================
# 3. PL038 IS REFUSED BEFORE ANY ARTIFACT EXISTS.
# ======================================================================================
class TestPl038IsRefused:
    @pytest.mark.parametrize("mark", ["PL038", "pl038", " PL038 "])
    def test_the_request_is_a_named_409_and_no_zip(self, component_route, mark):
        response = _get(component_route, mark)
        assert response.status_code == 409
        assert _refusal(response) == "COMPONENT_DRAWING_QUANTITY_CONFLICT"
        assert "QTY 2" in response.json()["detail"]["reason"]
        assert "1 + 1" in response.json()["detail"]["reason"]
        assert "zip" not in response.headers["content-type"]

    def test_the_quantity_conflict_is_not_reconciled(self, component_route):
        response = _get(component_route, "PL038")
        assert "No quantity is chosen" in response.json()["detail"]["reason"]


# ======================================================================================
# 4. SERVER-RESOLVED SOURCE IDENTITY — A CALLER CANNOT SUPPLY OR SUBSTITUTE IT.
# ======================================================================================
class TestSourceIdentity:
    def test_an_unknown_mark_is_a_404(self, component_route):
        response = _get(component_route, "PL999")
        assert response.status_code == 404
        assert _refusal(response) == "COMPONENT_DRAWING_MARK_NOT_STATED"

    def test_a_foreign_project_mark_would_fail_the_row_check(
            self, component_route, monkeypatch):
        """A mark reused by another project must not borrow its identity."""
        store = _store()
        members = _stored_members(store)
        changed = False
        for member in members:
            if member.get("mark") == "PL013":
                member["section"] = "64X8PL"
                changed = True
        assert changed
        monkeypatch.setattr(
            component_route.package, "default_repository", lambda: store)
        response = _get(component_route, "PL013")
        assert response.status_code == 409
        assert _refusal(response) == "COMPONENT_DRAWING_ROW_MISMATCH"

    def test_a_different_recorded_hash_is_a_409(self, component_route, monkeypatch):
        monkeypatch.setattr(
            component_route.package, "default_repository",
            lambda: _store(assy_sha="0" * 64))
        response = _get(component_route, "PL013")
        assert response.status_code == 409
        assert _refusal(response) == "COMPONENT_DRAWING_SOURCE_IDENTITY_MISMATCH"

    def test_a_substituted_page_drawing_number_is_a_409(
            self, component_route, monkeypatch):
        store = _store()
        page_row = next(
            row for row in store._table.rows
            if row["drawing_id"] == "drawing-assy" and row["page_number"] == ASSY_PAGE)
        page_row["payload"]["drawing_number"] = "006X"
        monkeypatch.setattr(
            component_route.package, "default_repository", lambda: store)
        response = _get(component_route, "PL013")
        assert response.status_code == 409
        assert _refusal(response) == "COMPONENT_DRAWING_SOURCE_IDENTITY_MISMATCH"

    def test_a_page_other_than_the_verified_source_page_is_a_422(self, component_route):
        response = _get(component_route, "PL013", _params(page="8"))
        assert response.status_code == 422
        assert _refusal(response) == "COMPONENT_DRAWING_PAGE_REFUSED"

    def test_a_caller_supplied_hash_is_not_a_selector(self, component_route):
        response = _get(
            component_route, "PL013",
            {**_params(), "content_sha256": ASSY_PDF_SHA256})
        assert response.status_code == 422
        assert _refusal(response) == "COMPONENT_DRAWING_SCOPE_FIELD_REFUSED"

    def test_a_missing_document_or_page_is_refused(self, component_route):
        assert _get(component_route, "PL013", {}).status_code == 422
        assert _get(
            component_route, "PL013", {"page": "7"}).status_code == 422
        assert _get(
            component_route, "PL013",
            {"document_id": ASSY_DOCUMENT_ID}).status_code == 422

    def test_a_duplicated_selector_is_refused(self, component_route):
        response = component_route.client().get(
            f"{ROUTE}/PL013",
            params=[("document_id", ASSY_DOCUMENT_ID),
                    ("page", str(ASSY_PAGE)), ("page", str(ASSY_PAGE))],
        )
        assert response.status_code == 422
        assert _refusal(response) == "COMPONENT_DRAWING_SCOPE_FIELD_REFUSED"

    def test_a_request_body_is_refused(self, component_route):
        response = component_route.client().request(
            "GET", f"{ROUTE}/PL013", params=_params(),
            content=b'{"content_sha256": "x"}')
        assert response.status_code == 422
        assert _refusal(response) == "COMPONENT_DRAWING_SCOPE_FIELD_REFUSED"

    def test_an_unrecorded_document_is_a_404(self, component_route):
        response = _get(
            component_route, "PL013",
            _params(document_id="document-not-recorded"))
        assert response.status_code == 404
        assert _refusal(response) == "SOURCE_SCOPE_DOCUMENT_NOT_RECORDED"


# ======================================================================================
# 5. SOURCE BYTES ARE A SEPARATE OBSERVATION, NEVER AUTHENTICITY.
# ======================================================================================
class TestSourceBytes:
    def test_unavailable_bytes_refuse_before_any_artifact(
            self, component_route, monkeypatch):
        """STAGE 51K4 — a component drawing is fabrication-related output.

        An unavailable source read is a REFUSAL, not a delivered artifact carrying a
        blocker. No ZIP and no component PDF is produced.
        """
        monkeypatch.setattr(
            component_route.package, "default_source_reader", _unavailable_reader)
        response = _get(component_route, "PL022")
        assert response.status_code == 409
        assert _refusal(response) == "SHOP_DRAWING_PACKAGE_SOURCE_BYTES_UNAVAILABLE"
        assert "zip" not in response.headers["content-type"]

    def test_altered_source_bytes_are_a_409_with_no_zip(
            self, component_route, monkeypatch):
        monkeypatch.setattr(
            component_route.package, "default_source_reader",
            lambda path: _SOURCE_PDF)
        response = _get(component_route, "PL022")
        assert response.status_code == 409
        assert _refusal(response) == "SHOP_DRAWING_PACKAGE_SOURCE_BYTE_MISMATCH"
        assert "zip" not in response.headers["content-type"]

    @pytest.mark.skipif(
        not ASSY_PDF.is_file(), reason="the verified ASSY source PDF is not present")
    def test_matching_source_bytes_are_reported(self, component_route, monkeypatch):
        monkeypatch.setattr(
            component_route.package, "default_source_reader",
            lambda path: ASSY_PDF.read_bytes())
        response = _get(component_route, "PL022")
        assert response.status_code == 200
        block = _manifest(response)["source_byte_identity"]
        assert block["status"] == "MATCH"
        assert block["claim"] == "SOURCE_BYTE_IDENTITY_MATCH"
        assert block["computed"]["content_sha256"] == ASSY_PDF_SHA256
        assert block["source_authenticity"] == "SOURCE_AUTHENTICITY_NOT_VERIFIED"
        assert block["seven_ag_verified"] is False


# ======================================================================================
# 6. AUTHENTICATION, DETERMINISM AND THE EXISTING ZIP CONTRACTS.
# ======================================================================================
class TestAuthorizationAndContracts:
    def test_authentication_runs_first(self, component_route):
        from fastapi.testclient import TestClient

        with TestClient(component_route.main.app) as bare:
            response = bare.get(f"{ROUTE}/PL013", params=_params())
        assert response.status_code == 401

    def test_another_workspace_member_may_read_the_component(self, component_route):
        """M1.1.1 — the caller need not own the project; the workspace rule admits
        every authenticated member. The source identity is still read from the
        project's own records, never from the caller."""
        response = component_route.client(PROJECT_ROW, OTHER).get(
            f"{ROUTE}/PL013", params=_params())
        assert response.status_code == 200, response.text

    def test_an_unknown_project_is_refused(self, component_route):
        response = component_route.client(None, OWNER).get(
            f"{ROUTE}/PL013", params=_params())
        assert response.status_code == 404

    @pytest.mark.parametrize("mark", MARKS)
    def test_repeated_requests_are_byte_identical(self, component_route, mark):
        one = _get(component_route, mark)
        two = _get(component_route, mark)
        assert one.status_code == two.status_code == 200
        assert one.content == two.content

    def test_the_source_scoped_shop_drawing_zip_is_unchanged(self, component_route):
        response = component_route.client().get(
            SHOP_DRAWINGS_ROUTE,
            params={"assembly": ASSEMBLY, "document_id": ASSY_DOCUMENT_ID,
                    "page": str(ASSY_PAGE)},
        )
        assert response.status_code == 200
        assert "A007-pilot-package.zip" in response.headers["content-disposition"]
        assert set(_archive(response).namelist()) == {
            "A007-schedule.pdf", "pilot-manifest.json"}
        manifest = json.loads(_archive(response).read("pilot-manifest.json"))
        assert manifest["schema"] == "steelspec-production-shop-drawing-package-4"
        assert manifest["status"] == "INCOMPLETE"
        assert manifest["project_wide_schedule_state"] == "CONFLICTED"
