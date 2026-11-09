"""THE PRODUCTION PILOT SHOP-DRAWING PACKAGE — recorded evidence, offline.

WHAT THIS FILE PROVES
=====================
The first production operation that turns a project's RECORDED evidence into the
downloadable package the offline A006 pilot proved: one assembly schedule, the
single-part member sheets the evidence actually supports, and a deterministic manifest
naming every blocked member and capability.

The three claims that matter most:

  * NOTHING IS INVENTED. A row that is unplaced, conflicted, incomplete, review-required,
    in a spelling collision, not EXACT in the catalogue or without a source page produces
    no sheet. Its exact reason is recorded.
  * NOTHING IS WRITTEN. The package is composed in memory and returned as a ZIP. The
    module imports no database client and no storage layer; the route accepts no decision
    and records no revision, claim, pointer or storage object.
  * THE OUTPUT IS HONEST. Every member page carries `PILOT REVIEW — NOT FOR
    CONSTRUCTION`, missing grades/weights/weld notes are stated, connection drawings are
    explicitly excluded, and no path returns READY.

WHAT IS REAL, AND WHAT IS DOUBLED
---------------------------------
    REAL      the schedule composition boundary, the schedule renderer, the single-part
              renderer, the CAD geometry path, the manifest and ZIP arithmetic, the
              production route and its J19 identity/authorization boundary.
    DOUBLED   the project store (the repository's own reads, answered in-process), the
              section catalogue (the local catalogue or a typed exact/fallback matcher),
              and the route's project-row read. Every double records what it was asked.

No live database, Storage, model or credential is touched. The A006 evidence is the
repository's offline Sarsfield capture fixtures; every other fixture is synthetic and
labelled as such.
"""
from __future__ import annotations

import ast
import datetime
import hashlib
import io
import json
import os
import types
import zipfile
from pathlib import Path

os.environ.setdefault("SUPABASE_URL", "https://shop-package.test.supabase.co")
os.environ.setdefault(
    "SUPABASE_SERVICE_ROLE_KEY", "shop-package-placeholder-not-a-credential"
)

import pytest  # noqa: E402
from pypdf import PdfReader  # noqa: E402

from app.cad_engine.assembly_schedule import (  # noqa: E402
    ASSEMBLY_SCHEDULE_COMPLETE,
    AssemblySchedule,
    AssemblyScheduleRow,
)
from app.drawing_generator.assembly_schedule_sheet import (  # noqa: E402
    build_assembly_schedule_pdf,
)
from app.engineering_data.section_catalogue import CatalogueMatcher  # noqa: E402
from app.production_assembly_schedule import (  # noqa: E402
    EVIDENCE_NO_RECORDED_READING,
    EVIDENCE_PROJECT_UNKNOWN,
    NO_DECISIONS,
    AssemblyEvidenceUnavailable,
    approved_decisions_for_project,
)
from app.production_shop_drawing_package import (  # noqa: E402
    CATALOGUE_SECTION_MISSING,
    CATALOGUE_SECTION_NOT_EXACT,
    CONNECTION_DRAWINGS_NOT_INCLUDED,
    ENGINEERING_VERIFICATION_NOT_PERFORMED,
    FABRICATION_READY_NOT_CLAIMED,
    GRADE_NOT_STATED,
    MEMBER_ROW_CONFLICTED,
    MEMBER_ROW_INCOMPLETE,
    MEMBER_ROW_REVIEW_REQUIRED,
    MEMBER_ROW_SPELLING_COLLISION,
    MEMBER_ROW_UNPLACED,
    MEMBER_SHEET_BLOCKED,
    PILOT_REVIEW_MARKING,
    SCHEDULE_NOT_COMPLETE,
    SHOP_DRAWING_PACKAGE_ASSEMBLY_REQUIRED,
    SOURCE_LINE_WEIGHT_NOT_RECORDED,
    WELD_NOTE_NOT_RECORDED,
    ShopDrawingPackageRefused,
    build_shop_drawing_package,
)
from tests import production_review_auth as auth  # noqa: E402
from tests.test_real_world_assembly_decision_wiring import (  # noqa: E402
    _all_three,
    _readers,
)
from tests.test_real_world_assembly_schedule_source import (  # noqa: E402
    ASSEMBLY,
    PROJECT,
    SARSFIELD_FILES,
    _drawing_set,
    _project_store,
)
from tests.test_real_world_j23_page_extraction_capture import (  # noqa: E402
    _CaptureTable,
    _record,
)
from tests.test_real_world_j24a_revision_zero_producer import (  # noqa: E402
    _Persisted,
    _drawing,
)
from tests.source_identity_helpers import (  # noqa: E402
    available as source_pdfs_available,
    identified_sarsfield_store,
    identified_single_document_store,
    register_synthetic_source,
    synthetic_pdf,
    read_registered_source,
)

DATE = datetime.date(2026, 1, 2)
LABEL = "proj-7lq (OFFLINE FIXTURE PROJECT ID)"
MATCHER = CatalogueMatcher()
DECISIONS = approved_decisions_for_project(PROJECT, readers=_readers(_all_three()))
OWNER = "shop-package-owner"
OTHER = "shop-package-other"
PROJECT_ROW = {
    "id": PROJECT,
    "user_id": OWNER,
    "name": "A006 fixture project",
    "status": "review",
    "created_at": "2026-01-02T03:04:05+00:00",
}

REPO = Path(__file__).resolve().parent.parent
PACKAGE_MODULE = REPO / "app" / "production_shop_drawing_package.py"
MAIN_MODULE = REPO / "app" / "main.py"
PACKAGE_ROUTE = "/production/review/{project_id}/shop-drawings"


# ======================================================================================
# Reading the produced bytes.
# ======================================================================================
def _identified_project_store():
    """The genuine capture store, plus the document rows built from the real PDFs."""
    if not source_pdfs_available():
        pytest.skip(
            "the verified Sarsfield source PDFs are required for a byte-verified "
            "project store")
    return identified_sarsfield_store(
        _project_store(*SARSFIELD_FILES), project_id=PROJECT)


def _build(
    output_dir,
    *,
    store=None,
    decisions=DECISIONS,
    label=LABEL,
    assembly=ASSEMBLY,
    project=PROJECT,
    matcher=MATCHER,
    source_reader=read_registered_source,
):
    return build_shop_drawing_package(
        project,
        assembly,
        output_dir=output_dir,
        project_id_label=label,
        repository=store if store is not None else _identified_project_store(),
        matcher=matcher,
        decisions=decisions,
        date=DATE,
        source_reader=source_reader,
    )


def _archive(package):
    return zipfile.ZipFile(io.BytesIO(package.zip_bytes))


def _names(package):
    return sorted(_archive(package).namelist())


def _file_bytes(package, name):
    return _archive(package).read(name)


def _manifest(package):
    return json.loads(_file_bytes(package, "pilot-manifest.json"))


def _pdf_pages(content):
    return [
        " ".join((page.extract_text() or "").split())
        for page in PdfReader(io.BytesIO(content)).pages
    ]


def _pdf_text(content):
    return " ".join(_pdf_pages(content))


def _codes(manifest):
    return {item["code"] for item in manifest["blocked_items"]}


# ======================================================================================
# Synthetic records, in the production store's own shapes.
# ======================================================================================
def _raw(mark, section, *, assembly="A1", length=1000, quantity=1):
    return {
        "mark": mark,
        "section": section,
        "length_mm": length,
        "quantity": quantity,
        "assembly_reference": assembly,
    }


def _page(*, members, number=1, drawing_number="SYN-1", revision="A"):
    return {
        "page_number": number,
        "drawing_number": drawing_number,
        "drawing_title": "synthetic",
        "revision": revision,
        "raw_connections": [],
        "parse_failed": False,
        "raw_members": list(members),
    }


def _member(mark, *, review_status="approved"):
    return {
        "id": f"member-{mark}",
        "mark": mark,
        "section_name": None,
        "review_status": review_status,
        "total_weight_kg": None,
    }


def _synthetic_store(*, pages, members, project="proj-synthetic"):
    table = _CaptureTable()
    _record(
        table,
        pages,
        run="run-synthetic",
        drawing="drawing-synthetic",
        drawing_set="set-synthetic",
        project=project,
    )
    store = _Persisted(
        drawing_sets=[_drawing_set(project, "set-synthetic", page_count=len(pages))],
        drawings=[
            _drawing("set-synthetic", "drawing-synthetic", page_count=len(pages))
        ],
        table=table,
        members={row["mark"]: row for row in members},
    )
    store.known_projects = (project,)
    # The source-byte contract requires EVERY contributing document to be identified.
    # A synthetic store is labelled as such and its bytes are a generated PDF, never a
    # real document.
    payload = synthetic_pdf(len(pages), label=f"synthetic {project}")
    storage_path = f"synthetic/{project}/source.pdf"
    register_synthetic_source(storage_path, payload)
    return identified_single_document_store(
        store, project_id=project, drawing_id="drawing-synthetic",
        payload=payload, page_count=len(pages), storage_path=storage_path,
    )


class _Resolution:
    def __init__(self, resolution, row):
        self.resolution = resolution
        self.catalogue_row = row


class _ResolvingMatcher:
    """The live matcher's two entry points, answered from a typed in-process table."""

    def __init__(self, rows, fallbacks=None):
        self.rows = dict(rows)
        self.fallbacks = dict(fallbacks or {})

    def match(self, token):
        return dict(self.rows.get(token) or self.fallbacks.get(token) or {}) or None

    def resolve(self, token):
        if token in self.rows:
            return _Resolution("EXACT", dict(self.rows[token]))
        if token in self.fallbacks:
            return _Resolution("SUFFIX_FALLBACK", dict(self.fallbacks[token]))
        return _Resolution("NONE", None)


class _NoEvidenceStore:
    """A project that exists (or does not) and carries no recorded reading."""

    def __init__(self, *, known=True):
        self.known = known
        self.calls: list[str] = []

    def get_project(self, project_id):
        self.calls.append("get_project")
        if not self.known:
            return None
        return {"id": project_id, "name": "no evidence", "status": "review"}

    def drawing_sets_for_project(self, project_id):
        self.calls.append("drawing_sets_for_project")
        return []

    def member_rows_for_project(self, project_id):
        self.calls.append("member_rows_for_project")
        return []


class _ReviewRequiredStore:
    """The genuine A006 store, with one persisted member held for review."""

    def __init__(self, inner, mark):
        self.inner = inner
        self.mark = mark

    def __getattr__(self, name):
        return getattr(self.inner, name)

    def member_rows_for_project(self, project_id):
        rows = []
        for row in self.inner.member_rows_for_project(project_id):
            row = dict(row)
            if row.get("mark") == self.mark:
                row["review_status"] = "review_required"
            rows.append(row)
        return rows


PFC_ROW = {
    "name": "250X90PFC",
    "family": "PFC",
    "depth": 250.0,
    "flange_width": 90.0,
    "flange_thickness": 15.0,
    "web_thickness": 8.0,
    "weight_per_metre": 35.5,
}
UB_ROW = {
    "name": "310UB40.4",
    "family": "UB",
    "depth": 304.0,
    "flange_width": 165.0,
    "flange_thickness": 10.2,
    "web_thickness": 6.1,
    "weight_per_metre": 40.4,
}


# ======================================================================================
# A. A006 with the three approved decisions — the reference package.
# ======================================================================================
def test_a006_with_decisions_is_a_pilot_package_with_the_supported_sheets(tmp_path):
    package = _build(tmp_path)
    manifest = _manifest(package)

    assert package.status == "PILOT"
    assert package.schedule_state == ASSEMBLY_SCHEDULE_COMPLETE
    assert _names(package) == [
        "054X-member.pdf",
        "A006-schedule.pdf",
        "CL006-member.pdf",
        "PL032-member.pdf",
        "PL052-member.pdf",
        "pilot-manifest.json",
    ]
    assert "055X-member.pdf" not in _names(package)

    assert manifest["status"] == "PILOT"
    assert "NOT A FABRICATION-READY PACKAGE" in manifest["status_meaning"]
    assert manifest["assembly"] == {
        "project_id": PROJECT,
        "project_id_label": LABEL,
        "assembly_reference": "A006",
        "schedule_state": "COMPLETE",
    }

    codes = _codes(manifest)
    assert {
        CATALOGUE_SECTION_MISSING,
        GRADE_NOT_STATED,
        SOURCE_LINE_WEIGHT_NOT_RECORDED,
        WELD_NOTE_NOT_RECORDED,
        CONNECTION_DRAWINGS_NOT_INCLUDED,
        ENGINEERING_VERIFICATION_NOT_PERFORMED,
        FABRICATION_READY_NOT_CLAIMED,
    } <= codes

    assert any(
        item["mark"] == "055X" and item["code"] == CATALOGUE_SECTION_MISSING
        for item in manifest["blocked_items"]
    )


def test_the_member_sheets_carry_the_real_values_and_the_pilot_banner(tmp_path):
    package = _build(tmp_path)

    pl032 = _pdf_text(_file_bytes(package, "PL032-member.pdf"))
    assert "FAB-PL032" in pl032
    assert "82X10PL" in pl032          # the APPROVED section, beside the captured one
    assert "218" in pl032

    for name in ("054X-member.pdf", "CL006-member.pdf", "PL032-member.pdf",
                 "PL052-member.pdf"):
        pages = _pdf_pages(_file_bytes(package, name))
        assert pages, name
        for page in pages:
            assert "PILOT REVIEW" in page.upper(), name
            assert "NOT FOR CONSTRUCTION" in page.upper(), name


def test_the_schedule_carries_all_five_marks_and_the_pilot_marking(tmp_path):
    package = _build(tmp_path)
    pages = _pdf_pages(_file_bytes(package, "A006-schedule.pdf"))
    text = " ".join(pages)

    for mark in ("054X", "055X", "CL006", "PL032", "PL052"):
        assert mark in text, mark
    assert "82x10FL" in text and "82X10PL" in text
    assert LABEL in text
    assert "NOT STATED" in text
    for page in pages:
        assert "PILOT REVIEW" in page.upper()
        assert "NOT FOR CONSTRUCTION" in page.upper()


def test_source_references_and_missing_evidence_are_stated(tmp_path):
    package = _build(tmp_path)
    manifest = _manifest(package)
    schedule = _pdf_text(_file_bytes(package, "A006-schedule.pdf"))

    assert manifest["source_references"]
    assert any("A006" in reference for reference in manifest["source_references"])
    pl032 = next(
        row for row in manifest["schedule_rows"] if row["mark"] == "PL032"
    )
    assert pl032["source_reference"] == "A006 page 6"
    assert pl032["source_page"] == 6
    assert "A006 page 6" in schedule

    assert manifest["weight_basis"]["kind"] == "SOURCE_LINE_TOTAL_NOT_RECORDED"
    assert manifest["weld_note"]["status"] == "NOT RECORDED"
    codes = _codes(manifest)
    assert GRADE_NOT_STATED in codes
    assert SOURCE_LINE_WEIGHT_NOT_RECORDED in codes
    assert WELD_NOTE_NOT_RECORDED in codes
    assert CONNECTION_DRAWINGS_NOT_INCLUDED in codes


def test_no_path_returns_ready_or_a_fabrication_claim(tmp_path):
    package = _build(tmp_path)
    manifest = _manifest(package)

    assert package.status in ("PILOT", "INCOMPLETE")
    assert manifest["status"] in ("PILOT", "INCOMPLETE")
    assert package.status != "READY"
    assert manifest["status"] != "READY"
    assert FABRICATION_READY_NOT_CLAIMED in _codes(manifest)
    assert ENGINEERING_VERIFICATION_NOT_PERFORMED in _codes(manifest)


# ======================================================================================
# B. A006 without decisions — the conflicts must block, not be guessed away.
# ======================================================================================
def test_a006_without_decisions_is_incomplete_and_blocks_the_conflicts(tmp_path):
    package = _build(tmp_path, decisions=NO_DECISIONS)
    manifest = _manifest(package)
    names = _names(package)
    codes = _codes(manifest)

    assert package.status == "INCOMPLETE"
    assert package.schedule_state == "CONFLICTED"
    assert SCHEDULE_NOT_COMPLETE in codes

    assert any(
        item["mark"] == "PL032" and item["code"] == MEMBER_ROW_UNPLACED
        for item in manifest["blocked_items"]
    )
    assert any(
        item["mark"] == "PL032" and item["code"] == MEMBER_ROW_CONFLICTED
        for item in manifest["blocked_items"]
    )
    assert any(
        item["mark"] == "054X" and item["code"] == MEMBER_ROW_SPELLING_COLLISION
        for item in manifest["blocked_items"]
    )
    assert any(
        item["mark"] == "054x" and item["code"] == MEMBER_ROW_SPELLING_COLLISION
        for item in manifest["blocked_items"]
    )

    assert "PL032-member.pdf" not in names
    assert "054X-member.pdf" not in names
    assert "054x-member.pdf" not in names
    # The uncontested, exact rows are still produced.
    assert "CL006-member.pdf" in names
    assert "PL052-member.pdf" in names


def test_pl032s_contradicting_statement_is_cited_in_the_manifest_and_sheet(tmp_path):
    """FABS drawing 046 page 38 states PL032 under assembly "1". The package reports the
    conflict; it must also cite the page that made it, without treating that page as an
    A006 statement."""
    package = _build(tmp_path)
    manifest = _manifest(package)
    rows = {row["mark"]: row for row in manifest["schedule_rows"]}
    pl032 = rows["PL032"]

    assert pl032["stated_assemblies"] == ["A006", "1"]
    assert any("drawing '046' page 38" in statement
               for statement in pl032["contradicting_statements"])
    assert not any("drawing '046'" in statement for statement in pl032["statements"])

    sheet = " ".join(_pdf_pages(_file_bytes(package, "A006-schedule.pdf")))
    assert "CONTRADICTING ASSEMBLY STATEMENT" in sheet
    assert "drawing '046' page 38" in sheet
    assert "does NOT place PL032 in A006" in sheet


def test_a_review_required_member_is_blocked(tmp_path):
    store = _ReviewRequiredStore(_identified_project_store(), "054X")
    package = _build(tmp_path, store=store)
    manifest = _manifest(package)

    assert package.schedule_state == ASSEMBLY_SCHEDULE_COMPLETE
    assert any(
        item["mark"] == "054X" and item["code"] == MEMBER_ROW_REVIEW_REQUIRED
        for item in manifest["blocked_items"]
    )
    assert "054X-member.pdf" not in _names(package)
    assert "CL006-member.pdf" in _names(package)


def test_two_marks_that_sanitize_to_one_filename_do_not_overwrite(tmp_path):
    """A silent overwrite would omit one member; the second sheet is refused instead."""
    store = _synthetic_store(
        pages=[_page(members=[_raw("A/B", "250X90PFC"),
                              _raw("A B", "250X90PFC")])],
        members=[_member("A/B"), _member("A B")],
    )
    matcher = _ResolvingMatcher({"250X90PFC": PFC_ROW})
    package = build_shop_drawing_package(
        "proj-synthetic", "A1", output_dir=tmp_path,
        project_id_label="synthetic", repository=store, matcher=matcher,
        decisions=NO_DECISIONS, date=DATE,
        source_reader=read_registered_source,
    )
    manifest = _manifest(package)

    single = [
        artifact for artifact in manifest["artifacts"]
        if artifact["artifact_kind"] == "SINGLE_PART"
    ]
    assert len(single) == 1
    assert single[0]["filename"] == "A_B-member.pdf"
    assert any(
        item["code"] == MEMBER_SHEET_BLOCKED
        for item in manifest["blocked_items"]
    )


# ======================================================================================
# C. Exact versus fallback catalogue answers.
# ======================================================================================
def test_a_fallback_answer_is_blocked_and_a_missing_answer_is_named(tmp_path):
    store = _synthetic_store(
        pages=[_page(members=[_raw("EXACT1", "250X90PFC"),
                              _raw("FALL1", "310UB40")])],
        members=[_member("EXACT1"), _member("FALL1")],
    )
    matcher = _ResolvingMatcher({"250X90PFC": PFC_ROW}, {"310UB40": UB_ROW})
    package = build_shop_drawing_package(
        "proj-synthetic", "A1", output_dir=tmp_path,
        project_id_label="synthetic", repository=store, matcher=matcher,
        decisions=NO_DECISIONS, date=DATE,
        source_reader=read_registered_source,
    )
    manifest = _manifest(package)
    names = _names(package)

    assert package.schedule_state == ASSEMBLY_SCHEDULE_COMPLETE
    assert "EXACT1-member.pdf" in names
    assert "FALL1-member.pdf" not in names
    assert any(
        item["mark"] == "FALL1" and item["code"] == CATALOGUE_SECTION_NOT_EXACT
        for item in manifest["blocked_items"]
    )
    assert any(
        entry["section"] == "310UB40"
        for entry in manifest["missing_catalogue_sections"]
    )
    assert "310UB40" in _pdf_text(_file_bytes(package, "A1-schedule.pdf"))


def test_a_missing_catalogue_section_is_blocked(tmp_path):
    store = _synthetic_store(
        pages=[_page(members=[_raw("MISS1", "999X99NOPE")])],
        members=[_member("MISS1")],
    )
    matcher = _ResolvingMatcher({})
    package = build_shop_drawing_package(
        "proj-synthetic", "A1", output_dir=tmp_path,
        project_id_label="synthetic", repository=store, matcher=matcher,
        decisions=NO_DECISIONS, date=DATE,
        source_reader=read_registered_source,
    )
    manifest = _manifest(package)

    assert "MISS1-member.pdf" not in _names(package)
    assert any(
        item["mark"] == "MISS1" and item["code"] == CATALOGUE_SECTION_MISSING
        for item in manifest["blocked_items"]
    )


def test_an_incomplete_member_row_is_blocked(tmp_path):
    store = _synthetic_store(
        pages=[_page(members=[_raw("INC1", "250X90PFC", length=None)])],
        members=[_member("INC1")],
    )
    matcher = _ResolvingMatcher({"250X90PFC": PFC_ROW})
    package = build_shop_drawing_package(
        "proj-synthetic", "A1", output_dir=tmp_path,
        project_id_label="synthetic", repository=store, matcher=matcher,
        decisions=NO_DECISIONS, date=DATE,
        source_reader=read_registered_source,
    )
    manifest = _manifest(package)

    assert package.schedule_state == "CONFLICTED"
    assert "INC1-member.pdf" not in _names(package)
    assert any(
        item["mark"] == "INC1" and item["code"] == MEMBER_ROW_INCOMPLETE
        for item in manifest["blocked_items"]
    )


# ======================================================================================
# D. Refusals — missing assembly, missing evidence, unknown project.
# ======================================================================================
def test_a_blank_assembly_is_refused(tmp_path):
    with pytest.raises(ShopDrawingPackageRefused) as refused:
        _build(tmp_path, assembly="   ")
    assert refused.value.code == SHOP_DRAWING_PACKAGE_ASSEMBLY_REQUIRED


def test_a_project_with_no_recorded_reading_is_refused_not_emptied(tmp_path):
    with pytest.raises(AssemblyEvidenceUnavailable) as refused:
        _build(tmp_path, store=_NoEvidenceStore(), decisions=NO_DECISIONS)
    assert refused.value.code == EVIDENCE_NO_RECORDED_READING


def test_an_unknown_project_is_refused(tmp_path):
    with pytest.raises(AssemblyEvidenceUnavailable) as refused:
        _build(tmp_path, store=_NoEvidenceStore(known=False), decisions=NO_DECISIONS)
    assert refused.value.code == EVIDENCE_PROJECT_UNKNOWN


# ======================================================================================
# E. Determinism, hashes and the ZIP.
# ======================================================================================
def test_manifest_hashes_and_bytes_are_reproducible(tmp_path):
    one = _build(tmp_path / "one")
    two = _build(tmp_path / "two")

    assert one.zip_bytes == two.zip_bytes
    assert one.manifest_bytes == two.manifest_bytes
    assert one.zip_filename == two.zip_filename

    for artifact in one.artifacts:
        first = _file_bytes(one, artifact.filename)
        second = _file_bytes(two, artifact.filename)
        assert first == second, artifact.filename
        assert hashlib.sha256(first).hexdigest() == artifact.sha256


# ======================================================================================
# F. Pagination — a large schedule must page, not clip or omit.
# ======================================================================================
def test_a_large_schedule_pages_without_omitting_rows():
    rows = tuple(
        AssemblyScheduleRow(
            mark=f"M{index:03d}",
            section="250X90PFC",
            length_mm=1000,
            quantity=1,
            grade="NOT SPECIFIED",
            membership_state="EXPLICIT",
            membership_reason="EXPLICIT_SOURCE_STATEMENT",
            stated_assemblies=("BIG",),
            statements=(),
            conflicts=(),
            unit_weight_kg_per_m=None,
            total_weight_kg=None,
        )
        for index in range(60)
    )
    schedule = AssemblySchedule(
        assembly_reference="BIG", rows=rows, state="COMPLETE",
    )
    pdf = build_assembly_schedule_pdf(
        schedule,
        assembly_reference="BIG",
        project_id_label="pagination fixture",
        source_references=["BIG-DWG: recorded reading, 60 page(s)"],
        row_sources={row.mark: "BIG-DWG page 1" for row in rows},
        blocked_items=["STATUS: PILOT — never READY or fabrication-ready."],
        limitations=["PILOT REVIEW — NOT FOR CONSTRUCTION."],
    )
    pages = _pdf_pages(pdf)
    text = " ".join(pages)

    assert len(pages) > 1, "60 schedule rows must not fit on one sheet silently"
    for row in rows:
        assert row.mark in text, row.mark
    for page in pages:
        assert "PILOT REVIEW" in page.upper()
        assert "NOT FOR CONSTRUCTION" in page.upper()


# ======================================================================================
# G. The production route — identity, ownership, refusals and the ZIP response.
# ======================================================================================
class _ProjectQuery:
    def __init__(self, row):
        self.row = row
        self.events: list[object] = []
        self._project_id = None

    def select(self, *_args, **_kwargs):
        self.events.append("select")
        return self

    def eq(self, column, value):
        self.events.append(("eq", column, value))
        if column == "id":
            self._project_id = value
        return self

    def single(self):
        self.events.append("single")
        return self

    def execute(self):
        self.events.append("execute")
        row = self.row if (
            self.row and self.row.get("id") == self._project_id
        ) else None
        return types.SimpleNamespace(data=row)

    def insert(self, *_args, **_kwargs):
        raise AssertionError("the package route must not insert")

    def update(self, *_args, **_kwargs):
        raise AssertionError("the package route must not update")

    def upsert(self, *_args, **_kwargs):
        raise AssertionError("the package route must not upsert")

    def delete(self, *_args, **_kwargs):
        raise AssertionError("the package route must not delete")


class _ProjectSupabase:
    """Only the one read the authorization boundary performs; every write refuses."""

    def __init__(self, row):
        self.row = row
        self.queries: list[_ProjectQuery] = []

    def table(self, name):
        assert name == "projects", f"unexpected table {name!r}"
        query = _ProjectQuery(self.row)
        self.queries.append(query)
        return query

    def rpc(self, *_args, **_kwargs):
        raise AssertionError("the package route must not call an rpc")

    @property
    def storage(self):
        raise AssertionError("the package route must not reach Storage")


def _client(main, tokens, row, user):
    from fastapi.testclient import TestClient

    main.supabase = _ProjectSupabase(row)
    return TestClient(main.app, headers=tokens.headers(user))


@pytest.fixture()
def route(monkeypatch):
    """The real production application under synthetic configuration, no `.env`."""
    with auth.synthetic_production() as namespace:
        import app.production_shop_drawing_package as package_module

        tokens = auth.install(monkeypatch, namespace)
        store = _identified_project_store()
        monkeypatch.setattr(package_module, "default_repository", lambda: store)
        monkeypatch.setattr(
            package_module, "default_section_matcher", lambda: MATCHER
        )
        monkeypatch.setattr(
            package_module, "default_source_reader", read_registered_source
        )
        monkeypatch.setattr(
            package_module,
            "default_decisions_for_project",
            lambda project_id: DECISIONS,
        )
        yield types.SimpleNamespace(
            main=namespace.main,
            package=package_module,
            tokens=tokens,
            client=lambda row=PROJECT_ROW, user=OWNER: _client(
                namespace.main, tokens, row, user
            ),
        )


def test_the_route_returns_the_zip_to_the_owner(route):
    response = route.client().get(
        f"/production/review/{PROJECT}/shop-drawings",
        params={"assembly": ASSEMBLY},
    )

    assert response.status_code == 200
    assert response.headers["content-type"] == "application/zip"
    assert "A006-pilot-package.zip" in response.headers["content-disposition"]

    archive = zipfile.ZipFile(io.BytesIO(response.content))
    assert "A006-schedule.pdf" in archive.namelist()
    assert "pilot-manifest.json" in archive.namelist()
    manifest = json.loads(archive.read("pilot-manifest.json"))
    assert manifest["status"] == "PILOT"
    assert manifest["assembly"]["project_id"] == PROJECT
    assert manifest["assembly"]["project_id_label"] == (
        f"A006 fixture project ({PROJECT})"
    )
    assert "055X" in {
        item["mark"] for item in manifest["blocked_items"] if item.get("mark")
    }


def test_the_route_requires_authentication(route):
    from fastapi.testclient import TestClient

    with TestClient(route.main.app) as bare:
        response = bare.get(
            f"/production/review/{PROJECT}/shop-drawings",
            params={"assembly": ASSEMBLY},
        )
    assert response.status_code == 401


def test_the_route_admits_another_workspace_member(route):
    """M1.1.1 — the package is project-scoped, not owner-scoped: any authenticated
    workspace member may read it."""
    response = route.client(PROJECT_ROW, OTHER).get(
        f"/production/review/{PROJECT}/shop-drawings",
        params={"assembly": ASSEMBLY},
    )
    assert response.status_code == 200, response.text


def test_the_route_refuses_an_unknown_project(route):
    response = route.client(None, OWNER).get(
        f"/production/review/{PROJECT}/shop-drawings",
        params={"assembly": ASSEMBLY},
    )
    assert response.status_code == 404


def test_the_route_requires_the_assembly_mark(route):
    response = route.client().get(
        f"/production/review/{PROJECT}/shop-drawings"
    )
    assert response.status_code == 422
    assert response.json()["detail"]["refusal"] == (
        SHOP_DRAWING_PACKAGE_ASSEMBLY_REQUIRED
    )


def test_the_route_reports_no_recorded_evidence(route, monkeypatch):
    monkeypatch.setattr(
        route.package, "default_repository", lambda: _NoEvidenceStore()
    )
    response = route.client().get(
        f"/production/review/{PROJECT}/shop-drawings",
        params={"assembly": ASSEMBLY},
    )
    assert response.status_code == 409
    assert response.json()["detail"]["refusal"] == EVIDENCE_NO_RECORDED_READING


def test_the_route_performs_no_database_write_storage_upload_or_claim(route):
    response = route.client().get(
        f"/production/review/{PROJECT}/shop-drawings",
        params={"assembly": ASSEMBLY},
    )
    assert response.status_code == 200

    # Every write on the doubled client refuses; the request succeeding is the proof
    # that none was reached. The only table read is the authorization boundary's own.
    assert [query.events[0] for query in route.main.supabase.queries] == ["select"]


# ======================================================================================
# H. The source-level boundaries.
# ======================================================================================
def test_the_resolution_literals_match_the_production_vocabulary():
    """The module mirrors the matcher's three strings without importing its client.

    Pinned here so a rename in `section_matcher` cannot silently turn every EXACT
    resolution into a fallback (or every fallback into an acceptance).
    """
    from app.engineering_data import section_matcher
    from app.production_shop_drawing_package import (
        RESOLUTION_EXACT as PACKAGE_EXACT,
        RESOLUTION_NONE as PACKAGE_NONE,
        RESOLUTION_SUFFIX_FALLBACK as PACKAGE_FALLBACK,
    )

    assert PACKAGE_EXACT == section_matcher.RESOLUTION_EXACT
    assert PACKAGE_FALLBACK == section_matcher.RESOLUTION_SUFFIX_FALLBACK
    assert PACKAGE_NONE == section_matcher.RESOLUTION_NONE


def test_the_module_imports_no_writer_and_calls_no_database_write():
    source = PACKAGE_MODULE.read_text(encoding="utf-8")
    tree = ast.parse(source)

    forbidden = {"insert", "update", "upsert", "delete", "rpc", "upload"}
    reached = {
        node.attr for node in ast.walk(tree)
        if isinstance(node, ast.Attribute) and node.attr in forbidden
    }
    assert reached == set(), reached

    imported = {
        node.module for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom) and node.module
    }
    for name in (
        "app.supabase_client",
        "app.production_fabrication_artifact",
        "app.production_fabrication_pointer",
        "app.production_review.project_review_claim",
        "app.engineering_data.connection_review_repository",
    ):
        assert name not in imported, name


def test_the_route_body_accepts_no_decision_and_performs_no_write():
    source = MAIN_MODULE.read_text(encoding="utf-8")
    start = source.index("def production_shop_drawing_package(")
    end = source.index("\n# ====", start)
    body = source[start:end]

    assert "build_shop_drawing_package" in body
    for forbidden in (
        "insert(",
        "update(",
        "upsert(",
        "delete(",
        ".rpc(",
        "upload(",
        "record_fabrication_pointer",
        "acquire_project_review_claim",
        "resolve_production_connection",
    ):
        assert forbidden not in body, forbidden


def test_the_frozen_route_inventory_includes_the_package_route():
    from tests import (
        test_real_world_j20_connection_review_persistence_gap as j20,
    )

    assert (("GET",), PACKAGE_ROUTE) in j20.FROZEN_ROUTES
    with auth.synthetic_production() as namespace:
        declared = j20._declared_routes(namespace.main.app)
    assert (("GET",), PACKAGE_ROUTE) in declared
    # The complete-set equality is deliberately NOT asserted here. The frozen list already
    # differs from the application in two pre-existing ways unrelated to this route: the
    # `/coexistence-decisions` route is absent from it, and the `/review` mount is present
    # only when `REVIEW_UI_ENABLED=true`. This test proves THIS route is both pinned and
    # actually registered; repairing the pre-existing inventory is a separate task.
