"""M66H2 — the candidate's explicit OpenAPI contract and runtime guards.

These tests are candidate-only: they prove the typed request model does not replace the
runtime parser, and that the documented response codes are present. They do not touch a
database.
"""
from __future__ import annotations

import os
from types import SimpleNamespace

os.environ.setdefault("SUPABASE_URL", "https://example.supabase.co")
os.environ.setdefault("SUPABASE_SERVICE_ROLE_KEY", "dummy")
os.environ.setdefault("ANTHROPIC_API_KEY", "dummy")
os.environ.setdefault("ARTIFACT_WORKING_DIR", "/tmp/steelspec-artifacts")

from fastapi.testclient import TestClient

from app.main import app, require_reviewer
from app.production_member_identities import (
    INPUT_REFUSED_MISSING_FIELD,
    INPUT_REFUSED_SERVER_OWNED_FIELD,
    MemberIdentityRefused,
    parse_decision_body,
)

ROUTE = "/production/review/{project_id}/section-identities"


def _request_schema():
    openapi = app.openapi()
    schema = openapi["paths"][ROUTE]["post"]["requestBody"]["content"][
        "application/json"]["schema"]
    ref = schema["$ref"]
    return openapi["components"]["schemas"][ref.rsplit("/", 1)[-1]]


def test_openapi_requires_member_id():
    schema = _request_schema()
    assert "member_id" in schema["properties"]
    assert "member_id" in schema["required"]
    for server_owned in (
        "decision_sequence",
        "source_drawing_id",
        "source_document_id",
        "source_drawing_revision",
        "catalogue_binding",
        "decision_contract_version",
    ):
        assert server_owned not in schema["properties"], server_owned


def test_openapi_documents_the_refusals_and_preserves_shop_drawings():
    openapi = app.openapi()
    responses = openapi["paths"][ROUTE]["post"]["responses"]
    assert {"200", "403", "404", "409", "422", "503"} <= set(responses)
    assert "/production/review/{project_id}/shop-drawings" in openapi["paths"]


def test_runtime_parser_still_rejects_a_missing_member_id():
    body = {
        "member_mark": "001", "drawing_token": "310UB40",
        "decision_kind": "RESOLVED_HUMAN", "rationale": "why",
        "expected_revision": 0,
    }
    try:
        parse_decision_body(body)
    except MemberIdentityRefused as refused:
        assert refused.code == INPUT_REFUSED_MISSING_FIELD
    else:
        raise AssertionError("a body without member_id must be refused")


def test_runtime_parser_still_rejects_a_server_owned_field():
    body = {
        "member_id": "member-1", "member_mark": "001",
        "drawing_token": "310UB40", "decision_kind": "RESOLVED_HUMAN",
        "rationale": "why", "expected_revision": 0,
        "decision_sequence": 2,
    }
    try:
        parse_decision_body(body)
    except MemberIdentityRefused as refused:
        assert refused.code == INPUT_REFUSED_SERVER_OWNED_FIELD
    else:
        raise AssertionError("a body naming decision_sequence must be refused")


def test_route_validation_rejects_missing_member_id_before_any_write():
    app.dependency_overrides[require_reviewer] = (
        lambda: SimpleNamespace(user_id="reviewer-1"))
    try:
        response = TestClient(app).post(
            "/production/review/project-1/section-identities",
            json={"member_mark": "001"},
        )
    finally:
        app.dependency_overrides.pop(require_reviewer, None)
    assert response.status_code == 422
