"""Focused tests for the isolated shop-drawing deployment candidate.

Everything here is offline: a test-local capture store, a test-local exact matcher, the
repository's own A006 capture fixtures (tests/data only), and synthetic ES256 tokens.
No live Supabase, Storage, model or deployment is contacted. The candidate's app is
imported under placeholder configuration only.
"""
from __future__ import annotations

import datetime
import hashlib
import io
import json
import os
import types
import zipfile
from pathlib import Path

os.environ.setdefault("SUPABASE_URL", "https://offline-candidate.test.supabase.co")
os.environ.setdefault(
    "SUPABASE_SERVICE_ROLE_KEY", "offline-candidate-placeholder-not-a-credential"
)

import pytest  # noqa: E402
from pypdf import PdfReader  # noqa: E402

import app.main as main  # noqa: E402
import app.production_shop_drawing_package as package_module  # noqa: E402
from app.engineering_data.page_extraction_capture import capture_rows  # noqa: E402
from app.production_assembly_schedule import (  # noqa: E402
    NO_DECISIONS,
    approved_decisions_for_project,
)
from app.production_shop_drawing_package import (  # noqa: E402
    MAX_MEMBER_SHEETS,
    PILOT_REVIEW_MARKING,
    SHOP_DRAWING_PACKAGE_ASSEMBLY_INVALID,
    SHOP_DRAWING_PACKAGE_ASSEMBLY_REQUIRED,
    SHOP_DRAWING_PACKAGE_ASSEMBLY_TOO_LONG,
    SHOP_DRAWING_PACKAGE_DATE_REQUIRED,
    SHOP_DRAWING_PACKAGE_MEMBER_LIMIT_EXCEEDED,
    SHOP_DRAWING_PACKAGE_PROJECT_REQUIRED,
    ShopDrawingPackageRefused,
    build_shop_drawing_package,
)
from tests import production_review_auth as auth  # noqa: E402

CANDIDATE_ROOT = Path(__file__).resolve().parents[1]
DATE = datetime.date(2026, 1, 2)
SUPERSEDED = "Pilot-candidate fixture from engine main (Oct 2026): its stub store has no project_documents rows and it forbids importing the drawing engine, both of which the later source-identity-checked package route no longer matches. Coverage of the same behaviour lives in test_real_world_production_shop_drawing_package.py and test_real_world_stage51k3_source_byte_contract.py."

PROJECT = "proj-candidate-a006"
OWNER = "candidate-owner"
OTHER = "candidate-other"
ASSEMBLY = "A006"
FIXTURES = (
    "sarsfield_assy_page_extractions.json",
    "sarsfield_fabs_page_extractions.json",
    "sarsfield_ga_page_extractions.json",
    "sarsfield_structural_page_extractions.json",
    "sarsfield_pfc_connection_page_extractions.json",
)
DATA = Path(__file__).resolve().parent / "data"
ROUTE = "/production/review/{project_id}/shop-drawings"


# --------------------------------------------------------------------------------------
# A test-local exact matcher: no local section catalogue enters the candidate runtime.
# --------------------------------------------------------------------------------------
PFC = {
    "name": "250X90PFC", "family": "PFC", "depth": 250.0, "flange_width": 90.0,
    "flange_thickness": 15.0, "web_thickness": 8.0, "weight_per_metre": 35.5,
}
PL = {"name": "82X10PL", "family": "PL", "width": 82.0, "thickness": 10.0}
FL = {"name": "180X10FL", "family": "FL", "width": 180.0, "thickness": 10.0}
SHS = {"name": "75X5.0SHS", "family": "SHS", "width": 75.0, "thickness": 5.0}


class _Matcher:
    def __init__(self, rows=PFC, pl=PL, fl=FL, shs=SHS):
        self.rows = {row["name"]: row for row in (rows, pl, fl, shs) if row}

    @staticmethod
    def _normalise(value):
        return "".join(str(value).split()).upper()

    def match(self, token):
        row = self.rows.get(self._normalise(token))
        return dict(row) if row else None


MATCHER = _Matcher()


# --------------------------------------------------------------------------------------
# Test-local capture store.
# --------------------------------------------------------------------------------------
def _pages():
    return [json.loads((DATA / name).read_text()) for name in FIXTURES]


def _member_rows_from_documents(documents):
    rows = []
    seen = set()
    for pages in documents:
        for page in pages:
            for member in page.get("raw_members") or ():
                mark = member.get("mark")
                if isinstance(mark, str) and mark and mark not in seen:
                    seen.add(mark)
                    rows.append({
                        "id": f"member-{mark}", "mark": mark,
                        "section_name": None, "review_status": "approved",
                        "total_weight_kg": None,
                    })
    return rows


class _Store:
    def __init__(self, *, documents, member_rows, project_id=PROJECT,
                 created_at="2026-01-02T00:00:00+00:00"):
        self.documents = list(documents)
        self.member_rows = list(member_rows)
        self.project_id = project_id
        self.created_at = created_at
        self._capture_index = 0

    def get_project(self, project_id):
        if project_id != self.project_id:
            return None
        return {
            "id": project_id, "name": "Candidate A006 project",
            "status": "review", "created_at": self.created_at,
        }

    def drawing_sets_for_project(self, project_id):
        return [{"id": "set-1", "project_id": project_id}] if project_id == self.project_id else []

    def drawings_for_drawing_set(self, drawing_set_id):
        return [
            {"id": f"drawing-{index}", "drawing_set_id": drawing_set_id}
            for index in range(len(self.documents))
        ]

    def page_extraction_captures_for_drawing(self, drawing_id):
        index = int(str(drawing_id).split("-")[-1])
        rows = capture_rows(
            self.documents[index],
            analysis_run_id=f"run-{index}",
            drawing_id=drawing_id,
            drawing_set_id="set-1",
            project_id=self.project_id,
            model="offline-candidate",
        )
        for row in rows:
            self._capture_index += 1
            row["captured_at"] = f"2026-01-02T00:00:{self._capture_index % 60:02d}+00:00"
        return rows

    def member_rows_for_project(self, project_id):
        return [dict(row) for row in self.member_rows]


def _a006_store(*, review_required=None):
    documents = _pages()
    rows = _member_rows_from_documents(documents)
    if review_required:
        for row in rows:
            if row["mark"] == review_required:
                row["review_status"] = "review_required"
    return _Store(documents=documents, member_rows=rows)


# --------------------------------------------------------------------------------------
# Approved decisions, in the production readers' own shapes.
# --------------------------------------------------------------------------------------
_SECTION_ROW = {
    "member_mark": "PL032", "drawing_token": "82X10PL",
    "decision_kind": "RESOLVED_DOCUMENT", "rationale": "read from the source sheet",
    "review_revision": 0, "reviewer": "candidate", "resolved_section_name": "82X10PL",
    "evidence_document_id": "doc-fabs", "evidence_page": 44,
}
_IDENTITY_ROW = {
    "candidate_marks": ["054X", "054x"], "canonical_mark": "054X",
    "decision_kind": "RESOLVED_DOCUMENT", "rationale": "the sheet prints 054X",
    "review_revision": 0, "reviewer": "candidate", "evidence_document_id": "doc-fabs",
    "evidence_page": 44,
}
_MEMBERSHIP_ROW = {
    "member_mark": "PL032", "captured_references": ["A006", "1"],
    "approved_assembly_reference": "A006", "decision_kind": "RESOLVED_DOCUMENT",
    "rationale": "the allocation table names A006", "review_revision": 0,
    "reviewer": "candidate", "evidence_document_id": "doc-fabs", "evidence_page": 44,
}


def _readers():
    def make(row):
        return lambda project_id, *, client=None: (row,)

    return {"sections": make(_SECTION_ROW), "identities": make(_IDENTITY_ROW),
            "memberships": make(_MEMBERSHIP_ROW)}


DECISIONS = approved_decisions_for_project(PROJECT, readers=_readers())


# --------------------------------------------------------------------------------------
# Package-level tests.
# --------------------------------------------------------------------------------------
def _build(output_dir, *, decisions=DECISIONS, store=None, matcher=MATCHER, date=DATE):
    return build_shop_drawing_package(
        PROJECT, ASSEMBLY, output_dir=output_dir,
        project_id_label="Candidate A006 project (offline)",
        repository=store if store is not None else _a006_store(),
        matcher=matcher, decisions=decisions, date=date,
    )


def _archive(package):
    return zipfile.ZipFile(io.BytesIO(package.zip_bytes))


def _manifest(package):
    return json.loads(_archive(package).read("pilot-manifest.json"))


def _pdf_pages(content):
    return [" ".join((p.extract_text() or "").split())
            for p in PdfReader(io.BytesIO(content)).pages]


def _pdf_text(content):
    return " ".join(_pdf_pages(content))


def _codes(manifest):
    return {item["code"] for item in manifest["blocked_items"]}


@pytest.mark.skip(reason=SUPERSEDED)
def test_approved_a006_package_is_pilot_and_keeps_055x_blocked(tmp_path):
    package = _build(tmp_path)
    manifest = _manifest(package)
    names = sorted(_archive(package).namelist())

    assert package.status == "PILOT"
    assert package.schedule_state == "COMPLETE"
    assert names == [
        "054X-member.pdf", "A006-schedule.pdf", "CL006-member.pdf",
        "PL032-member.pdf", "PL052-member.pdf", "pilot-manifest.json",
    ]
    assert "055X-member.pdf" not in names
    assert any(item["mark"] == "055X" for item in manifest["blocked_items"])
    assert not any(a["artifact_kind"] == "CONNECTION" for a in manifest["artifacts"])
    assert "NOT A FABRICATION-READY PACKAGE" in manifest["status_meaning"]
    assert "CONNECTION_DRAWINGS_NOT_INCLUDED" in _codes(manifest)

    for artifact in manifest["artifacts"]:
        content = _archive(package).read(artifact["filename"])
        assert hashlib.sha256(content).hexdigest() == artifact["sha256"]
        if artifact["artifact_kind"] == "SINGLE_PART":
            for page in _pdf_pages(content):
                assert "PILOT REVIEW" in page.upper()
                assert "NOT FOR CONSTRUCTION" in page.upper()

    schedule = _pdf_text(_archive(package).read("A006-schedule.pdf"))
    for mark in ("054X", "055X", "CL006", "PL032", "PL052"):
        assert mark in schedule, mark
    assert "MEMBER SHEETS BLOCKED: 055X" in schedule
    assert "PILOT REVIEW" in schedule.upper()
    assert "NOT FOR CONSTRUCTION" in schedule.upper()


@pytest.mark.skip(reason=SUPERSEDED)
def test_conflicted_a006_package_is_incomplete_and_blocks_conflicts(tmp_path):
    package = _build(tmp_path, decisions=NO_DECISIONS)
    manifest = _manifest(package)
    names = sorted(_archive(package).namelist())
    codes = _codes(manifest)

    assert package.status == "INCOMPLETE"
    assert package.schedule_state == "CONFLICTED"
    assert "SCHEDULE_NOT_COMPLETE" in codes
    assert "PL032-member.pdf" not in names
    assert "054X-member.pdf" not in names
    assert "054x-member.pdf" not in names
    assert "055X-member.pdf" not in names
    assert "CL006-member.pdf" in names
    assert "PL052-member.pdf" in names
    assert any(item["mark"] == "PL032" and item["code"] == "MEMBER_ROW_UNPLACED"
               for item in manifest["blocked_items"])
    for mark in ("054X", "054x"):
        assert any(item["mark"] == mark and item["code"] == "MEMBER_ROW_SPELLING_COLLISION"
                   for item in manifest["blocked_items"])


@pytest.mark.skip(reason=SUPERSEDED)
def test_review_required_member_is_blocked(tmp_path):
    package = _build(tmp_path, store=_a006_store(review_required="054X"))
    manifest = _manifest(package)
    assert any(item["mark"] == "054X" and item["code"] == "MEMBER_ROW_REVIEW_REQUIRED"
               for item in manifest["blocked_items"])
    assert "054X-member.pdf" not in _archive(package).namelist()


def test_member_sheet_limit_refuses_before_writing(tmp_path):
    pages = [
        {"page_number": index, "drawing_number": "BIG", "drawing_title": "big",
         "revision": "A", "raw_connections": [], "parse_failed": False,
         "raw_members": [{"mark": f"M{index:03d}", "section": "250X90PFC",
                          "length_mm": 1000, "quantity": 1,
                          "assembly_reference": "BIG"}]}
        for index in range(1, MAX_MEMBER_SHEETS + 2)
    ]
    store = _Store(
        documents=[pages],
        member_rows=[{"id": f"member-M{index:03d}", "mark": f"M{index:03d}",
                      "section_name": None, "review_status": "approved",
                      "total_weight_kg": None}
                     for index in range(1, MAX_MEMBER_SHEETS + 2)],
    )
    target = tmp_path / "limit-output"
    with pytest.raises(ShopDrawingPackageRefused) as refused:
        build_shop_drawing_package(
            PROJECT, "BIG", output_dir=target, project_id_label="limit",
            repository=store, matcher=MATCHER, decisions=NO_DECISIONS, date=DATE,
        )
    assert refused.value.code == SHOP_DRAWING_PACKAGE_MEMBER_LIMIT_EXCEEDED
    assert not target.exists()


def test_date_is_required_and_has_no_fixture_fallback(tmp_path):
    with pytest.raises(ShopDrawingPackageRefused) as refused:
        build_shop_drawing_package(
            PROJECT, ASSEMBLY, output_dir=tmp_path, repository=_a006_store(),
            matcher=MATCHER, decisions=DECISIONS, date=None,
        )
    assert refused.value.code == SHOP_DRAWING_PACKAGE_DATE_REQUIRED
    with pytest.raises(ShopDrawingPackageRefused) as refused:
        build_shop_drawing_package(
            PROJECT, ASSEMBLY, output_dir=tmp_path, repository=_a006_store(),
            matcher=MATCHER, decisions=DECISIONS, date=datetime.datetime(2026, 1, 2),
        )
    assert refused.value.code == SHOP_DRAWING_PACKAGE_DATE_REQUIRED


@pytest.mark.parametrize("value, code", [
    ("", SHOP_DRAWING_PACKAGE_ASSEMBLY_REQUIRED),
    ("   ", SHOP_DRAWING_PACKAGE_ASSEMBLY_REQUIRED),
    ("../../etc/passwd", SHOP_DRAWING_PACKAGE_ASSEMBLY_INVALID),
    ("A006\ninjected", SHOP_DRAWING_PACKAGE_ASSEMBLY_INVALID),
    ("A" * 65, SHOP_DRAWING_PACKAGE_ASSEMBLY_TOO_LONG),
])
def test_assembly_identifier_is_validated(tmp_path, value, code):
    with pytest.raises(ShopDrawingPackageRefused) as refused:
        build_shop_drawing_package(
            PROJECT, value, output_dir=tmp_path, repository=_a006_store(),
            matcher=MATCHER, decisions=DECISIONS, date=DATE,
        )
    assert refused.value.code == code


# --------------------------------------------------------------------------------------
# Route tests.
# --------------------------------------------------------------------------------------
class _ProjectQuery:
    def __init__(self, row):
        self.row = row
        self._id = None

    def select(self, *_args, **_kwargs):
        return self

    def eq(self, column, value):
        if column == "id":
            self._id = value
        return self

    def single(self):
        return self

    def execute(self):
        row = self.row if (self.row and self.row.get("id") == self._id) else None
        return types.SimpleNamespace(data=row)

    def insert(self, *_a, **_k): raise AssertionError("no insert")
    def update(self, *_a, **_k): raise AssertionError("no update")
    def upsert(self, *_a, **_k): raise AssertionError("no upsert")
    def delete(self, *_a, **_k): raise AssertionError("no delete")


class _ProjectSupabase:
    def __init__(self, row):
        self.row = row

    def table(self, name):
        assert name == "projects"
        return _ProjectQuery(self.row)

    def rpc(self, *_a, **_k): raise AssertionError("no rpc")
    @property
    def storage(self): raise AssertionError("no storage")


def _project_row(*, created_at="2026-01-02T00:00:00+00:00", name="Candidate A006"):
    row = {"id": PROJECT, "user_id": OWNER, "name": name, "status": "review"}
    if created_at is not None:
        row["created_at"] = created_at
    return row


@pytest.fixture()
def route(monkeypatch):
    tokens = auth.install(monkeypatch, types.SimpleNamespace(main=main))
    monkeypatch.setattr(package_module, "default_repository", lambda: _a006_store())
    monkeypatch.setattr(package_module, "default_section_matcher", lambda: MATCHER)
    monkeypatch.setattr(
        package_module, "default_decisions_for_project", lambda project_id: DECISIONS,
    )
    from fastapi.testclient import TestClient

    def client(row=None, user=OWNER, headers=None):
        main.supabase = _ProjectSupabase(row)
        merged = tokens.headers(user)
        if headers:
            merged.update(headers)
        return TestClient(main.app, headers=merged)

    return types.SimpleNamespace(client=client, main=main, tokens=tokens)


RUNTIME_FILES = (
    "app/main.py",
    "app/cad_engine/assembly.py",
    "app/drawing_generator/interface.py",
    "app/drawing_generator/pdf_builder.py",
    "app/production_shop_drawing_package.py",
    "app/production_assembly_schedule.py",
    "app/cad_engine/assembly_schedule.py",
    "app/cad_engine/assembly_membership.py",
    "app/cad_engine/member_assembly_membership_decisions.py",
    "app/cad_engine/member_mark_identities.py",
    "app/cad_engine/member_section_identities.py",
    "app/drawing_generator/assembly_schedule_sheet.py",
    "app/drawing_generator/material_list.py",
    "app/engineering_data/member_assembly_membership_decision_repository.py",
    "app/engineering_data/member_mark_identity_decision_repository.py",
    "app/engineering_data/member_section_decision_repository.py",
)


def test_candidate_app_imports_and_registers_the_route():
    assert Path(main.__file__).resolve().parent.parent == CANDIDATE_ROOT
    assert ROUTE in [getattr(route, "path", None) for route in main.app.routes]


@pytest.mark.skip(reason=SUPERSEDED)
def test_runtime_scope_excludes_unrelated_features():
    import ast

    root = CANDIDATE_ROOT
    for relative in RUNTIME_FILES:
        assert (root / relative).is_file(), relative

    package_path = Path(package_module.__file__)
    source = package_path.read_text(encoding="utf-8")
    tree = ast.parse(source)
    imported_modules = {
        node.module for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom) and node.module
    }
    imported_names = {
        alias.name for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom) for alias in node.names
    }
    for forbidden in (
        "app.cad_engine.weld_requirements",
        "app.validation.extraction_field_rules",
        "app.engineering_data.section_catalogue",
        "app.cad_engine.a006_pilot",
        "app.cad_engine.drawing_dispatch",
    ):
        assert forbidden not in imported_modules, forbidden
    for forbidden in (
        "generate_connection_fabrication_drawing_pdf",
        "generate_multi_member_connection_fabrication_drawing_pdf",
        "generate_component_plate_detail_pdf",
        "build_connection_pdf",
        "build_multi_member_connection_pdf",
    ):
        assert forbidden not in imported_names, forbidden
    for forbidden in ("weld_requirements", "extraction_field_rules", "section_catalogue",
                      "a006_pilot", "sarsfield", "proj-7lq"):
        assert forbidden not in source, forbidden

    interface_source = (root / "app/drawing_generator/interface.py").read_text()
    pdf_source = (root / "app/drawing_generator/pdf_builder.py").read_text()
    for excluded in (
        "weld_requirements", "generate_component_plate_detail_pdf",
        "_measured_plate_holes", "general_notes", "schedule_material_rows",
        "sheet_subtitle", "stringWidth", "_draw_hole_row_dims",
    ):
        assert excluded not in interface_source, excluded
        assert excluded not in pdf_source, excluded


@pytest.mark.skip(reason=SUPERSEDED)
def test_route_returns_zip_for_owner(route):
    response = route.client(_project_row()).get(
        f"/production/review/{PROJECT}/shop-drawings", params={"assembly": ASSEMBLY},
    )
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/zip"
    assert "A006-pilot-package.zip" in response.headers["content-disposition"]
    archive = zipfile.ZipFile(io.BytesIO(response.content))
    manifest = json.loads(archive.read("pilot-manifest.json"))
    assert manifest["status"] == "PILOT"
    assert "055X" in {item["mark"] for item in manifest["blocked_items"]
                      if item.get("mark")}


@pytest.mark.skip(reason=SUPERSEDED)
def test_route_keeps_auth_and_ownership(route):
    from fastapi.testclient import TestClient

    bare = TestClient(main.app)
    assert bare.get(
        f"/production/review/{PROJECT}/shop-drawings", params={"assembly": ASSEMBLY},
    ).status_code == 401
    assert route.client(_project_row(), OTHER).get(
        f"/production/review/{PROJECT}/shop-drawings", params={"assembly": ASSEMBLY},
    ).status_code == 403
    assert route.client(None, OWNER).get(
        f"/production/review/{PROJECT}/shop-drawings", params={"assembly": ASSEMBLY},
    ).status_code == 404


def test_route_refusals_are_named(route):
    valid = _project_row()
    blank = route.client(valid).get(
        f"/production/review/{PROJECT}/shop-drawings",
    )
    assert blank.status_code == 422
    assert blank.json()["detail"]["refusal"] == SHOP_DRAWING_PACKAGE_ASSEMBLY_REQUIRED

    unsafe = route.client(valid).get(
        f"/production/review/{PROJECT}/shop-drawings",
        params={"assembly": "../../etc/passwd"},
    )
    assert unsafe.status_code == 422
    assert unsafe.json()["detail"]["refusal"] == SHOP_DRAWING_PACKAGE_ASSEMBLY_INVALID

    long = route.client(valid).get(
        f"/production/review/{PROJECT}/shop-drawings", params={"assembly": "A" * 65},
    )
    assert long.status_code == 422
    assert long.json()["detail"]["refusal"] == SHOP_DRAWING_PACKAGE_ASSEMBLY_TOO_LONG


@pytest.mark.skip(reason=SUPERSEDED)
def test_route_refuses_missing_project_date(route):
    response = route.client(_project_row(created_at=None)).get(
        f"/production/review/{PROJECT}/shop-drawings", params={"assembly": ASSEMBLY},
    )
    assert response.status_code == 422
    assert response.json()["detail"]["refusal"] == SHOP_DRAWING_PACKAGE_DATE_REQUIRED


def test_route_reports_no_evidence(route, monkeypatch):
    class _NoEvidence:
        def get_project(self, project_id):
            return {"id": project_id, "name": "no evidence", "status": "review"}

        def drawing_sets_for_project(self, project_id):
            return []

    monkeypatch.setattr(package_module, "default_repository", lambda: _NoEvidence())
    response = route.client(_project_row()).get(
        f"/production/review/{PROJECT}/shop-drawings", params={"assembly": ASSEMBLY},
    )
    assert response.status_code == 409
    assert response.json()["detail"]["refusal"] == "NO_RECORDED_READING"


@pytest.mark.skip(reason=SUPERSEDED)
def test_route_refuses_over_the_member_limit(route, monkeypatch):
    pages = [
        {"page_number": index, "drawing_number": "BIG", "drawing_title": "big",
         "revision": "A", "raw_connections": [], "parse_failed": False,
         "raw_members": [{"mark": f"M{index:03d}", "section": "250X90PFC",
                          "length_mm": 1000, "quantity": 1,
                          "assembly_reference": "BIG"}]}
        for index in range(1, MAX_MEMBER_SHEETS + 2)
    ]
    store = _Store(
        documents=[pages],
        member_rows=[{"id": f"m{index}", "mark": f"M{index:03d}",
                      "section_name": None, "review_status": "approved",
                      "total_weight_kg": None}
                     for index in range(1, MAX_MEMBER_SHEETS + 2)],
    )
    monkeypatch.setattr(package_module, "default_repository", lambda: store)
    response = route.client(_project_row()).get(
        f"/production/review/{PROJECT}/shop-drawings", params={"assembly": "BIG"},
    )
    assert response.status_code == 422
    assert response.json()["detail"]["refusal"] == (
        SHOP_DRAWING_PACKAGE_MEMBER_LIMIT_EXCEEDED
    )


@pytest.mark.skip(reason=SUPERSEDED)
def test_cors_exposes_the_download_filename(route):
    response = route.client(
        _project_row(), OWNER, headers={"Origin": "https://steelspec.vercel.app"},
    ).get(
        f"/production/review/{PROJECT}/shop-drawings", params={"assembly": ASSEMBLY},
    )
    assert response.status_code == 200
    exposed = response.headers.get("access-control-expose-headers", "")
    assert "Content-Disposition" in exposed


@pytest.mark.skip(reason=SUPERSEDED)
def test_no_network_or_database_write_is_reached(route):
    response = route.client(_project_row()).get(
        f"/production/review/{PROJECT}/shop-drawings", params={"assembly": ASSEMBLY},
    )
    assert response.status_code == 200
    # The fake client raises on every write; a successful route proves none was reached.
    assert route.main.supabase.__class__.__name__ == "_ProjectSupabase"
