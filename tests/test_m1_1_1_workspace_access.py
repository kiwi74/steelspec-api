"""M1.1.1 — WORKSPACE-WIDE PROJECT ACCESS (backend).

The approved model: any authenticated SteelSpec workspace user may reach every
project and use the normal backend project workflows. Project ownership is not an
access barrier. Authentication, project existence, storage-owner namespacing,
reviewer identity and every evidence-integrity check remain.

These tests use the real authorization rule, the real routes and real dependency
overrides. They do not reach a database, Storage, an AI model or the network; the
project row and the few collaborators each route reads are doubled at the seams
the route itself uses.

The migration is AUTHORED, NOT APPLIED. Its checks here are static SQL inspection
and do not connect to a database.
"""
from __future__ import annotations

import types
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.production_review.authorization import (
    ACCESS_ALLOWED,
    ACCESS_PROJECT_UNKNOWN,
    ACCESS_UNIDENTIFIED,
    authorize_project,
)
from app.production_review.identity import ReviewerIdentity
from app.production_review.project_read import ProjectReviewRecord

REPO = Path(__file__).resolve().parents[1]
MIGRATION = (
    REPO / "supabase" / "migrations"
    / "20261105010000_m1_1_1_workspace_project_read_access.sql"
)

PROJECT = "project-owned-by-user-b"
OWNER = "user-b"
COLLEAGUE = "user-a"
OTHER_COLLEAGUE = "user-c"


# --------------------------------------------------------------------------------------
# Doubles — only the seams these routes actually use.
# --------------------------------------------------------------------------------------
class _ProjectQuery:
    def __init__(self, rows):
        self.rows = rows
        self.filters: dict = {}
        self._single = False

    def select(self, *_args, **_kwargs):
        return self

    def eq(self, column, value):
        self.filters[column] = value
        return self

    def single(self):
        self._single = True
        return self

    def execute(self):
        rows = [
            row for row in self.rows
            if all(row.get(column) == value for column, value in self.filters.items())
        ]
        return types.SimpleNamespace(data=(rows[0] if rows else None))


class _ProjectClient:
    """`supabase`, serving only the `projects` row the route authorizes."""

    def __init__(self, rows):
        self.rows = rows
        self.tables_read: list[str] = []

    def table(self, name):
        assert name == "projects", f"the route read {name!r}"
        self.tables_read.append(name)
        return _ProjectQuery(self.rows)


def _identity(user_id: str) -> ReviewerIdentity:
    return ReviewerIdentity(
        user_id=user_id,
        role="authenticated",
        issuer="https://tests.invalid/auth/v1",
        expires_at=4102444800,
    )


def _review_record(project_id: str = PROJECT) -> ProjectReviewRecord:
    return ProjectReviewRecord(
        project_id=project_id,
        project_status="review",
        source_format="PDF",
        uploaded_file_path=None,
        warnings=(),
        coverage=None,
        failures=None,
        drawing_sets=(),
    )


@pytest.fixture()
def override_identity():
    """Override the real `require_reviewer` for exactly one test."""
    import app.main as main

    installed: list[str] = []

    def install(user_id: str) -> None:
        main.app.dependency_overrides[main.require_reviewer] = (
            lambda: _identity(user_id))
        installed.append(user_id)

    yield install
    main.app.dependency_overrides.clear()


# --------------------------------------------------------------------------------------
# 1-5. Authorization: authentication yes, ownership no; unknown project is 404.
# --------------------------------------------------------------------------------------
def _review_surface(monkeypatch, *, project_rows=None):
    """The real review route, with its record read and rendering doubled."""
    import app.main as main

    rows = (
        [{"id": PROJECT, "user_id": OWNER, "name": "A project", "status": "review"}]
        if project_rows is None else project_rows
    )
    client = _ProjectClient(rows)
    monkeypatch.setattr(main, "supabase", client)
    monkeypatch.setattr(
        main, "read_project_record",
        lambda project_id, project_row=None: _review_record(project_id),
    )
    captured: list = []

    def render(binding, *, notice=None, action_prefix=""):
        captured.append(binding)
        return f"project={binding.project_id}"

    monkeypatch.setattr(main, "render_bound_review", render)
    return client, captured


def test_user_a_can_read_user_bs_project(monkeypatch, override_identity):
    _review_surface(monkeypatch)
    override_identity(COLLEAGUE)

    response = TestClient(_main_app()).get(f"/production/review/{PROJECT}")

    assert response.status_code == 200, response.text
    assert PROJECT in response.text


def test_user_b_can_read_the_same_project(monkeypatch, override_identity):
    _review_surface(monkeypatch)
    override_identity(OWNER)

    response = TestClient(_main_app()).get(f"/production/review/{PROJECT}")

    assert response.status_code == 200, response.text
    assert PROJECT in response.text


def test_another_workspace_member_is_admitted_as_themselves(monkeypatch, override_identity):
    """The caller and the project's recorded owner are named separately: the
    binding's identity is the caller and its storage namespace is the owner."""
    _, captured = _review_surface(monkeypatch)
    override_identity(COLLEAGUE)

    TestClient(_main_app()).get(f"/production/review/{PROJECT}")

    assert captured[0].identity.user_id == COLLEAGUE
    assert captured[0].storage_owner_id == OWNER
    assert captured[0].project_id == PROJECT


def test_missing_authentication_is_rejected(monkeypatch):
    _review_surface(monkeypatch)

    response = TestClient(_main_app()).get(f"/production/review/{PROJECT}")

    assert response.status_code == 401
    assert response.json()["detail"]["refusal"] == "IDENTITY_NO_TOKEN"


@pytest.mark.parametrize("header,code", [
    ("Bearer", "IDENTITY_MALFORMED_TOKEN"),
    ("Basic dXNlcjpwYXNz", "IDENTITY_MALFORMED_TOKEN"),
    ("sometoken", "IDENTITY_MALFORMED_TOKEN"),
    ("Bearer not-a-token", "IDENTITY_UNVERIFIED"),
])
def test_invalid_authentication_is_rejected(monkeypatch, header, code):
    _review_surface(monkeypatch)

    response = TestClient(_main_app()).get(
        f"/production/review/{PROJECT}", headers={"Authorization": header})

    assert response.status_code == 401
    assert response.json()["detail"]["refusal"] == code


def test_an_unknown_project_is_404(monkeypatch, override_identity):
    _review_surface(monkeypatch, project_rows=[])
    override_identity(COLLEAGUE)

    response = TestClient(_main_app()).get("/production/review/no-such-project")

    assert response.status_code == 404
    assert response.json()["detail"] == "Project not found"


def test_no_project_owner_403_remains_on_the_route(monkeypatch, override_identity):
    _review_surface(monkeypatch)
    override_identity(COLLEAGUE)

    response = TestClient(_main_app()).get(f"/production/review/{PROJECT}")

    assert response.status_code != 403


def test_the_owner_refusal_codes_are_gone():
    import app.production_review.authorization as rules

    assert not hasattr(rules, "ACCESS_NOT_OWNER")
    assert not hasattr(rules, "ACCESS_PROJECT_OWNER_UNKNOWN")


# --------------------------------------------------------------------------------------
# 6. Query/body fields cannot impersonate or elevate.
# --------------------------------------------------------------------------------------
def test_query_fields_cannot_change_the_identity(monkeypatch, override_identity):
    _, captured = _review_surface(monkeypatch)
    override_identity(COLLEAGUE)

    response = TestClient(_main_app()).get(
        f"/production/review/{PROJECT}",
        params={"user_id": OWNER, "reviewer": OWNER, "role": "admin",
                "owner": OWNER, "authorized": "true"},
    )

    assert response.status_code == 200, response.text
    assert captured[0].identity.user_id == COLLEAGUE


def test_a_body_reviewer_field_is_refused_by_name(monkeypatch, override_identity):
    _review_surface(monkeypatch)
    override_identity(COLLEAGUE)

    response = TestClient(_main_app()).post(
        f"/production/review/{PROJECT}/document-role",
        json={"document_id": "doc-1", "role": "ASSEMBLY", "reviewer": OWNER},
    )

    assert response.status_code == 422
    assert response.json()["detail"]["refusal"] == (
        "DOCUMENT_ROLE_INPUT_REFUSED_SERVER_OWNED_FIELD")


# --------------------------------------------------------------------------------------
# 7. Evidence reads: the project's namespace, not the caller's.
# --------------------------------------------------------------------------------------
def test_evidence_crop_uses_the_projects_recorded_owner_namespace(
    monkeypatch, override_identity,
):
    import app.main as main

    _review_surface(monkeypatch)
    override_identity(COLLEAGUE)
    seen: list = []

    def resolve(project_id, *, owner_id, **selector):
        seen.append((project_id, owner_id, selector))
        return types.SimpleNamespace(to_response=lambda: {"ok": True})

    monkeypatch.setattr(main, "resolve_evidence_view", resolve)

    response = TestClient(_main_app()).get(
        f"/production/review/{PROJECT}/source-inventory/evidence/crop",
        params={
            "drawing_id": "drawing-1",
            "page_number": "1",
            "analysis_run_id": "run-1",
            "annotation_x": "0.1",
            "annotation_y": "0.2",
        },
    )

    assert response.status_code == 200, response.text
    assert seen == [(PROJECT, OWNER, {
        "evidence_kind": "SOURCE_TEXT",
        "drawing_id": "drawing-1",
        "page_number": 1,
        "analysis_run_id": "run-1",
        "annotation_x": 0.1,
        "annotation_y": 0.2,
    })]


# --------------------------------------------------------------------------------------
# 8. Ingestion uses the project's recorded storage namespace.
# --------------------------------------------------------------------------------------
def test_ingestion_files_under_the_projects_owner_not_the_caller(
    monkeypatch, override_identity,
):
    import app.main as main

    _review_surface(monkeypatch)
    override_identity(COLLEAGUE)
    ingested: list = []

    def ingest(**kwargs):
        ingested.append(kwargs)
        return []

    monkeypatch.setattr(main, "ingest_documents", ingest)

    response = TestClient(_main_app()).post(
        f"/projects/{PROJECT}/documents",
        files={"files": ("a.pdf", b"%PDF-1.4\n")},
    )

    assert response.status_code == 200, response.text
    assert ingested[0]["owner_id"] == OWNER
    assert ingested[0]["owner_id"] != COLLEAGUE
    assert ingested[0]["project_id"] == PROJECT


def test_ingestion_refuses_a_project_with_no_storage_namespace(
    monkeypatch, override_identity,
):
    _review_surface(
        monkeypatch,
        project_rows=[{"id": PROJECT, "user_id": None, "name": "Unowned"}],
    )
    override_identity(COLLEAGUE)

    response = TestClient(_main_app()).post(
        f"/projects/{PROJECT}/documents",
        files={"files": ("a.pdf", b"%PDF-1.4\n")},
    )

    assert response.status_code == 409
    assert response.json()["detail"]["refusal"] == (
        "INGEST_REFUSED_PROJECT_OWNER_UNKNOWN")


# --------------------------------------------------------------------------------------
# 9. Anonymous access is denied.
# --------------------------------------------------------------------------------------
def test_anonymous_cannot_read_project_data(monkeypatch):
    _review_surface(monkeypatch)

    for path in (
        f"/production/review/{PROJECT}",
        f"/production/review/{PROJECT}/review",
        f"/production/review/{PROJECT}/workflow",
        f"/production/review/{PROJECT}/annotations",
        f"/production/review/{PROJECT}/evidence",
    ):
        response = TestClient(_main_app()).get(path)
        assert response.status_code == 401, path


# --------------------------------------------------------------------------------------
# 10-12. Migration, privacy and clarification safeguards.
# --------------------------------------------------------------------------------------
def _sql() -> str:
    return MIGRATION.read_text(encoding="utf-8")


def _statements() -> str:
    """The migration with its `--` comment lines removed, lower-cased.

    The header deliberately NAMES the things the migration does not touch
    (`profiles`, `invoices`, `anon`, `fabrication-drawings`); only executable SQL
    is inspected for those names.
    """
    lines = [
        line for line in _sql().splitlines()
        if not line.lstrip().startswith("--")
    ]
    return "\n".join(lines).lower()


def test_migration_replaces_exactly_the_verified_read_policies():
    text = _sql()
    lowered = text.lower()

    tables = (
        "projects", "drawing_sets", "drawings", "drawing_pages", "analysis_runs",
        "steel_members", "connections", "bolt_groups", "connection_members",
        "connection_plates", "weld_details", "review_items",
    )
    drops = (
        "Users can view own projects", "Users can view own drawing sets",
        "Users can view own drawings", "Users can view own drawing pages",
        "Users can view own analysis runs", "Users can view own steel members",
        "Users can view own connections", "Users can view own bolt groups",
        "Users can view own connection members", "Users can view own connection plates",
        "Users can view own weld details", "Users can view own review items",
    )
    for table in tables:
        assert f"on public.{table};" in text, table
    for policy in drops:
        assert f'drop policy if exists "{policy}"' in text, policy
    assert text.count("for select to authenticated using (true);") == 12
    assert lowered.count("begin;") == 1
    assert lowered.count("commit;") == 1


def test_migration_covers_the_four_storage_buckets_only():
    text = _sql()
    for policy, bucket in (
        ("Users can view own drawing files", "drawings"),
        ("Users can view own drawing page images", "drawing-pages"),
        ("Users can view own reports", "reports"),
        ("Users can view own uploaded files", "uploads"),
    ):
        assert f'drop policy if exists "{policy}" on storage.objects;' in text
        assert f"bucket_id = '{bucket}'::text" in text
    assert "fabrication-drawings" not in _statements()
    assert text.count("on storage.objects for select to authenticated") == 4


def test_migration_preserves_privacy_writes_and_private_buckets():
    statements = _statements()

    assert "public.profiles" not in statements
    assert "public.invoices" not in statements
    assert "public.steel_sections" not in statements
    assert "clarification" not in statements
    assert "storage.buckets" not in statements
    assert "for insert" not in statements
    assert "for update" not in statements
    assert "for delete" not in statements
    assert " to anon" not in statements
    assert "public = true" not in statements
    assert "storage.objects for all" not in statements


# --------------------------------------------------------------------------------------
# 11. Clarification authority and external-link safeguards.
# --------------------------------------------------------------------------------------
def _clarification_helpers():
    from tests.test_m1_clarification_foundation import (
        bind_evidence,
        create_question,
        make_service,
        send_engineer_link,
    )

    return bind_evidence, create_question, make_service, send_engineer_link


def test_any_workspace_identity_may_act_as_fabricator():
    from app.production_clarification_workflow.domain import (
        AUTHORITY_FABRICATOR_INTERPRETATION,
        ROLE_FABRICATOR,
    )

    bind_evidence, create_question, make_service, _ = _clarification_helpers()
    service, _, _ = make_service()
    record = create_question(service, engineer=False)
    bind_evidence(service, record.clarification_id)
    service.send_clarification(
        record.clarification_id,
        actor_role=ROLE_FABRICATOR,
        actor_identity="workspace-member-2",
        recipient_name="Workspace Fabricator",
        recipient_email="fabricator@example.com",
        role=ROLE_FABRICATOR,
    )

    result = service.record_owner_fabricator_response(
        record.clarification_id,
        actor_role=ROLE_FABRICATOR,
        actor_identity="workspace-member-2",
        option_id="SEPARATE-MEMBERS",
    )

    assert result.decision.respondent_identity == "workspace-member-2"
    assert result.decision.authority_state == AUTHORITY_FABRICATOR_INTERPRETATION


def test_a_workspace_identity_cannot_answer_an_engineering_question():
    from app.production_clarification_workflow.domain import (
        OWNER_CANNOT_ANSWER_ENGINEERING,
        ROLE_FABRICATOR,
    )

    _, create_question, make_service, send_engineer_link = _clarification_helpers()
    service, _, _ = make_service()
    record = create_question(service, engineer=True)
    send_engineer_link(service, record.clarification_id)

    with pytest.raises(Exception) as refused:
        service.record_owner_fabricator_response(
            record.clarification_id,
            actor_role=ROLE_FABRICATOR,
            actor_identity="workspace-member-2",
            option_id="041-IS-C1",
        )

    assert getattr(refused.value, "code", None) == OWNER_CANNOT_ANSWER_ENGINEERING


def test_an_external_response_stays_unverified_and_role_scoped():
    from app.production_clarification_workflow.domain import (
        AUTHORITY_EXTERNAL_RESPONDENT_UNVERIFIED,
        IDENTITY_UNVERIFIED_LINK,
        ROLE_ENGINEER,
        ROLE_NOT_PERMITTED,
        ROLE_PROJECT_OWNER,
    )

    _, create_question, make_service, send_engineer_link = _clarification_helpers()
    service, _, _ = make_service()
    record = create_question(service, engineer=True)
    issued = send_engineer_link(service, record.clarification_id)

    result = service.record_external_response(
        issued.token,
        respondent_name="External Engineer",
        option_id="043-IS-C1",
    )

    assert result.decision.identity_status == IDENTITY_UNVERIFIED_LINK
    assert result.decision.authority_state == AUTHORITY_EXTERNAL_RESPONDENT_UNVERIFIED
    assert result.decision.respondent_role == ROLE_ENGINEER

    # A share link is scoped to fabricator, engineer or designer: the project-owner
    # role cannot be issued an external link, so the bearer surface stays role-bounded.
    # A fresh service and DRAFT are used because the answered clarification is no
    # longer sendable.
    role_service, _, _ = make_service()
    fabricator_record = create_question(role_service, engineer=False)
    with pytest.raises(Exception) as refused:
        role_service.send_clarification(
            fabricator_record.clarification_id,
            actor_role=ROLE_PROJECT_OWNER,
            actor_identity="workspace-member-2",
            recipient_name="Owner",
            recipient_email="owner@example.com",
            role=ROLE_PROJECT_OWNER,
        )

    assert getattr(refused.value, "code", None) == ROLE_NOT_PERMITTED


def _main_app():
    import app.main as main

    return main.app
