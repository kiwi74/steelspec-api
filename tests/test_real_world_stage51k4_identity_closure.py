"""STAGE 51K4 — SOURCE-IDENTITY CONTRACT CLOSURE.

WHAT THIS FILE PROVES
=====================
The source-byte identity contract is enforceable at the ACTUAL output boundaries, not
merely inside a helper:

  * scoped and project-wide shop-drawing packages apply the SAME policy: a source read
    that is not a verified MATCH is a REFUSAL before any output exists;
  * a component drawing (fabrication-related output) applies the same policy;
  * refusal is atomic — no schedule, member sheet, manifest, ZIP or partial component
    sheet survives a failed render or verification;
  * the manifest distinguishes a verified identity (MATCH, computed fields) from
    independent source authenticity (always NOT_VERIFIED);
  * the offline A006 pilot is EXPLICITLY SEGREGATED as a diagnostic artifact with no
    source-byte identity claim, and cannot be mistaken for a source-verified package;
  * no route can bypass the builders by invoking a lower-level composition or renderer;
  * A006 still cites PL032 to ASSY page 6, keeps FABS page 38's contradiction separate,
    and remains blocked by the 055X catalogue gap and the unresolved welded connection.

The stores are explicitly isolated, local, in-process test stores. No production record,
database, Storage, model or credential is touched.
"""
from __future__ import annotations

import ast
import io
import json
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.production_assembly_schedule import NO_DECISIONS
from app.production_shop_drawing_package import (
    CATALOGUE_SECTION_MISSING,
    CONNECTION_DRAWINGS_NOT_INCLUDED,
    ComponentDrawingBundleRefused,
    ShopDrawingPackageRefused,
    build_component_drawing_bundle,
    build_shop_drawing_package,
)
from app.production_source_byte_identity import (
    SOURCE_DOCUMENT_BYTES_UNAVAILABLE,
)
from tests import production_review_auth as auth
from tests.source_identity_helpers import (
    SOURCE_DIR,
    available,
    identified_sarsfield_store,
)
from tests.test_real_world_a007_component_delivery_route import (
    ASSY_PDF_SHA256,
    ASSY_DOCUMENT_ID,
    ASSY_PAGE,
)
from tests.test_real_world_assembly_schedule_source import (
    PROJECT,
    SARSFIELD_FILES,
    _project_store,
)
from tests.test_real_world_production_shop_drawing_package import (
    ASSEMBLY,
    OWNER,
    PROJECT_ROW,
    _client,
)
from tests.test_real_world_schedule_scope_package import (
    _NoCatalogue,
    _store,
    _unavailable_reader,
)
from tests.test_real_world_a006_pilot_review_package import (
    _build as build_a006_pilot,
)

REPO = Path(__file__).resolve().parents[1]
APP = REPO / "app"
needs_sources = pytest.mark.skipif(
    not available(),
    reason=f"the verified Sarsfield source PDFs are not present in {SOURCE_DIR}",
)


def _identified_store():
    return identified_sarsfield_store(
        _project_store(*SARSFIELD_FILES), project_id=PROJECT)


def _manifest_of(response):
    archive = zipfile.ZipFile(io.BytesIO(response.content))
    return json.loads(archive.read("pilot-manifest.json"))


def _pinned_reader(storage_path):
    """The real pinned bytes the `_store()` document rows record."""
    if storage_path.endswith("ASSY.pdf"):
        return (SOURCE_DIR / "ASSY.pdf").read_bytes()
    if storage_path.endswith("FABS.pdf"):
        return (SOURCE_DIR / "FABS.pdf").read_bytes()
    raise OSError(f"no pinned source at {storage_path!r}")


# ======================================================================================
# 1. SCOPED AND PROJECT-WIDE SHOPPING ROUTES APPLY THE SAME POLICY.
# ======================================================================================
@pytest.fixture()
def shop_route(monkeypatch):
    """The real shop-drawing route, with an isolated store and a chosen reader."""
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
            package_module, "default_source_reader", _unavailable_reader)
        yield SimpleNamespace(
            package=package_module,
            store=store,
            client=lambda: _client(namespace.main, tokens, PROJECT_ROW, OWNER),
        )


def _shop_query(*, scoped: bool) -> dict:
    params = {"assembly": "A007"}
    if scoped:
        params.update(document_id=ASSY_DOCUMENT_ID, page=str(ASSY_PAGE))
    return params


class TestBothShopDrawingPathsRefuseUnavailable:
    def test_scoped_route_refuses_with_no_zip(self, shop_route):
        response = shop_route.client().get(
            f"/production/review/{PROJECT}/shop-drawings",
            params=_shop_query(scoped=True))
        assert response.status_code == 409
        assert response.json()["detail"]["refusal"] == (
            SOURCE_DOCUMENT_BYTES_UNAVAILABLE)
        assert "zip" not in response.headers["content-type"]

    def test_project_wide_route_refuses_with_no_zip(self, shop_route):
        response = shop_route.client().get(
            f"/production/review/{PROJECT}/shop-drawings",
            params=_shop_query(scoped=False))
        assert response.status_code == 409
        assert response.json()["detail"]["refusal"] == (
            SOURCE_DOCUMENT_BYTES_UNAVAILABLE)
        assert "zip" not in response.headers["content-type"]

    @needs_sources
    def test_a_matching_reader_produces_both_paths_with_match_identity(
            self, shop_route, monkeypatch):
        monkeypatch.setattr(
            shop_route.package, "default_source_reader", _pinned_reader)
        for scoped in (True, False):
            response = shop_route.client().get(
                f"/production/review/{PROJECT}/shop-drawings",
                params=_shop_query(scoped=scoped))
            assert response.status_code == 200
            manifest = _manifest_of(response)
            if scoped:
                block = manifest["source_byte_identity"]
                assert block["status"] == "MATCH"
                assert block["computed"]["content_sha256"] == ASSY_PDF_SHA256
            else:
                block = manifest["source_documents"]
                assert block["status"] == "MATCH"
                assert block["document_count"] == 2
            assert block["source_authenticity"] == (
                "SOURCE_AUTHENTICITY_NOT_VERIFIED")
            assert manifest["status"] != "READY"


# ======================================================================================
# 2. COMPONENT DRAWINGS HAVE THE SAME POLICY.
# ======================================================================================
@needs_sources
class TestComponentDrawingRefusesUnavailable:
    @pytest.fixture(autouse=True)
    def _no_production_decisions(self, monkeypatch):
        import app.production_shop_drawing_package as package_module

        # The component bundle composes a project-wide schedule for its row check; the
        # decision reader is a production database read, so the isolated test states none.
        monkeypatch.setattr(
            package_module, "default_decisions_for_project",
            lambda project_id: NO_DECISIONS)

    def _build(self, tmp_path, reader):
        return build_component_drawing_bundle(
            PROJECT,
            "PL013",
            document_id=ASSY_DOCUMENT_ID,
            page_number=ASSY_PAGE,
            output_dir=tmp_path,
            project_id_label="test",
            repository=_store(),
            source_reader=reader,
        )

    def test_unavailable_bytes_refuse_with_no_output(self, tmp_path):
        out = tmp_path / "out"
        with pytest.raises(ComponentDrawingBundleRefused) as caught:
            self._build(out, _unavailable_reader)
        assert caught.value.code == SOURCE_DOCUMENT_BYTES_UNAVAILABLE
        assert not out.exists()

    def test_matching_bytes_produce_a_match_manifest(self, tmp_path):
        bundle = self._build(
            tmp_path, lambda path: (SOURCE_DIR / "ASSY.pdf").read_bytes())
        assert bundle.manifest["source_byte_identity"]["status"] == "MATCH"
        assert bundle.manifest["source_byte_identity"]["computed"][
            "content_sha256"] == ASSY_PDF_SHA256
        assert bundle.manifest["status_flags"]["source_authenticity"] == (
            "SOURCE_AUTHENTICITY_NOT_VERIFIED")
        assert bundle.manifest["fabrication_ready"] is False

    def test_a_renderer_failure_leaves_no_component_sheet(self, tmp_path, monkeypatch):
        import app.cad_engine.a007_pl013_component as module

        def fail(output_path, *, date):
            Path(output_path).write_bytes(b"partial")
            raise RuntimeError("renderer failed")

        monkeypatch.setattr(module, "render_component", fail)
        out = tmp_path / "out"
        with pytest.raises(RuntimeError):
            self._build(out, lambda path: (SOURCE_DIR / "ASSY.pdf").read_bytes())
        assert out.exists()
        assert list(out.iterdir()) == []


# ======================================================================================
# 3. SHOP-DRAWING REFUSAL IS ATOMIC.
# ======================================================================================
@needs_sources
class TestShopDrawingRefusalIsAtomic:
    def _build(self, out, reader):
        return build_shop_drawing_package(
            PROJECT,
            ASSEMBLY,
            output_dir=out,
            repository=_identified_store(),
            matcher=_NoCatalogue(),
            decisions=NO_DECISIONS,
            source_reader=reader,
        )

    def test_an_identity_refusal_creates_no_output_directory(self, tmp_path):
        out = tmp_path / "out"
        with pytest.raises(ShopDrawingPackageRefused) as caught:
            self._build(out, _unavailable_reader)
        assert caught.value.code == SOURCE_DOCUMENT_BYTES_UNAVAILABLE
        assert not out.exists()

    def test_a_schedule_renderer_failure_leaves_no_partial_package(
            self, tmp_path, monkeypatch):
        """Member sheets are rendered BEFORE the schedule. A schedule failure must
        remove them too, so no apparent deliverable survives the refusal."""
        import app.production_shop_drawing_package as package_module
        from tests.test_real_world_production_shop_drawing_package import (
            _build as build_production_a006,
        )

        def fail(*args, **kwargs):
            raise RuntimeError("schedule renderer failed")

        monkeypatch.setattr(package_module, "build_assembly_schedule_pdf", fail)
        out = tmp_path / "out"
        with pytest.raises(RuntimeError):
            build_production_a006(out)
        assert out.exists()
        assert list(out.iterdir()) == []

    def test_a_zip_packaging_failure_leaves_no_partial_package(
            self, tmp_path, monkeypatch):
        """The schedule, member sheets and manifest are already on disk when the ZIP is
        built. A packaging failure must remove them all, not leave a half-package."""
        import app.production_shop_drawing_package as package_module
        from tests.test_real_world_production_shop_drawing_package import (
            _build as build_production_a006,
        )

        def fail(*args, **kwargs):
            raise RuntimeError("zip packaging failed")

        monkeypatch.setattr(package_module, "_deterministic_zip", fail)
        out = tmp_path / "out"
        with pytest.raises(RuntimeError):
            build_production_a006(out)
        assert out.exists()
        assert list(out.iterdir()) == []


# ======================================================================================
# 4. LOWER-LEVEL CALLERS CANNOT BYPASS THE CONTRACT.
# ======================================================================================
def _route_bodies():
    tree = ast.parse((APP / "main.py").read_text(encoding="utf-8"))
    bodies = {}
    for node in tree.body:
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        decorated = any(
            isinstance(decorator, ast.Call)
            and isinstance(decorator.func, ast.Attribute)
            and decorator.func.attr in {"get", "post", "put", "patch", "delete"}
            for decorator in node.decorator_list
        )
        if decorated:
            bodies[node.name] = ast.unparse(node)
    return bodies


class TestNoRouteBypassesTheBuilders:
    def test_only_the_two_package_routes_call_the_output_builders(self):
        bodies = _route_bodies()
        package_callers = {
            name for name, body in bodies.items()
            if "build_shop_drawing_package(" in body
        }
        component_callers = {
            name for name, body in bodies.items()
            if "build_component_drawing_bundle(" in body
        }
        assert package_callers == {"production_shop_drawing_package"}
        assert component_callers == {"production_component_drawing"}

    def test_no_route_reaches_a_lower_level_composition_or_renderer(self):
        bodies = _route_bodies()
        for name, body in bodies.items():
            for forbidden in (
                "assembly_schedule_for_project(",
                "assembly_schedule_for_scope(",
                "assert_source_scope_current(",
                "build_assembly_schedule_pdf(",
            ):
                assert forbidden not in body, (name, forbidden)

    def test_the_schedule_renderer_is_reached_only_through_reviewed_callers(self):
        callers = set()
        for path in APP.rglob("*.py"):
            text = path.read_text(encoding="utf-8")
            if "build_assembly_schedule_pdf(" in text and "def build_assembly_schedule_pdf" not in text:
                callers.add(str(path.relative_to(REPO)))
        assert callers == {
            "app/production_shop_drawing_package.py",
            "app/cad_engine/a006_pilot.py",
        }, callers

    def test_review_evidence_and_resolution_are_not_source_package_routes(self):
        bodies = _route_bodies()
        for name in ("production_welded_evidence_artifact",
                     "production_connection_resolve"):
            body = bodies[name]
            assert "build_shop_drawing_package(" not in body
            assert "build_component_drawing_bundle(" not in body
        assert "resolve_production_connection(" in (
            bodies["production_connection_resolve"])

    def test_the_reviewed_fabrication_path_has_its_own_7ag_policy(self):
        """The reviewed fabrication package is artifact-digest/7AG based, not a
        source-byte-verified shop package. It must not carry the source-identity blocks.
        """
        for name in (
            "cad_engine/fabrication_package.py",
            "production_review_resolution.py",
        ):
            text = (APP / name).read_text(encoding="utf-8")
            assert "source_byte_identity" not in text, name
            assert "source_documents" not in text, name
        assert "7AG" in (APP / "cad_engine" / "fabrication_package.py").read_text(
            encoding="utf-8")


# ======================================================================================
# 5. THE DIAGNOSTIC PILOT IS EXPLICITLY SEGREGATED.
# ======================================================================================
class TestA006PilotIsDiagnosticOnly:
    def test_the_pilot_declares_no_source_byte_identity(self, tmp_path):
        package = build_a006_pilot(tmp_path)
        manifest = json.loads(package.manifest_path.read_text())
        block = manifest["source_identity"]
        assert block["status"] == "NOT_VERIFIED"
        assert block["basis"] == "DIAGNOSTIC_PILOT_REPLAYED_SCHEDULE"
        assert block["source_byte_identity"] == "NOT_ESTABLISHED"
        assert block["production_package"] is False
        assert block["source_authenticity"] == (
            "SOURCE_AUTHENTICITY_NOT_VERIFIED")
        assert "source_documents" not in manifest
        assert manifest["status"] != "READY"


# ======================================================================================
# 6. A006 EVIDENCE AND REMAINING BLOCKERS.
# ======================================================================================
@needs_sources
class TestA006ProductionEvidenceStillHolds:
    def _package(self, tmp_path):
        from tests.test_real_world_production_shop_drawing_package import (
            _build as build_production_a006,
        )

        return build_production_a006(tmp_path)

    def test_pl032_is_assy_page_6_and_fabs_page_38_is_a_contradiction(
            self, tmp_path):
        manifest = self._package(tmp_path).manifest
        row = next(item for item in manifest["schedule_rows"]
                   if item["mark"] == "PL032")
        assert row["source_page"] == 6
        assert row["source_reference"] == "A006 page 6"
        assert any("054x" in statement and "page 44" in statement
                   for statement in row["statements"])
        assert any("046" in statement and "page 38" in statement
                   and "assembly_reference '1'" in statement
                   for statement in row["contradicting_statements"])
        assert not any("page 45" in statement for statement in row["statements"])

    def test_the_catalogue_and_welded_connection_blockers_remain(self, tmp_path):
        manifest = self._package(tmp_path).manifest
        codes = {item["code"] for item in manifest["blocked_items"]}
        assert CATALOGUE_SECTION_MISSING in codes
        assert CONNECTION_DRAWINGS_NOT_INCLUDED in codes
        assert any(
            item.get("mark") == "055X"
            and item["code"] == CATALOGUE_SECTION_MISSING
            and "230x75PFC" in item["detail"]
            for item in manifest["blocked_items"]
        )
        assert manifest["status"] != "READY"
        assert manifest.get("fabrication_ready", False) is False
