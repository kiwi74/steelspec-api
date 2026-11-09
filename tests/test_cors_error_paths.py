"""CORS error-path regression tests.

The application's CORSMiddleware wraps ordinary responses and HTTPException
responses. Starlette's ServerErrorMiddleware, however, is OUTSIDE it, so an
unhandled exception would otherwise produce a 500 with no
Access-Control-Allow-Origin. These tests pin the catch-all handler's behaviour
for allowed and disallowed origins, and pin the existing preflight/success/4xx
behaviour so the correction cannot disturb it.

No database, Supabase, network or production service is reached. `tests/conftest.py`
supplies inert placeholder configuration before `app.config` is imported.
"""

from __future__ import annotations

from contextlib import contextmanager
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

import app.main as main

ALLOWED = "https://steelspec.vercel.app"
DISALLOWED = "https://example.invalid"
REVIEW_PATH = "/production/review/project-1/review"
GENERIC_DETAIL = "The SteelSpec service could not complete this request."


@pytest.fixture(autouse=True)
def _clear_dependency_overrides():
    """The app is a module-level singleton; never leak a test override into another."""
    main.app.dependency_overrides.clear()
    yield
    main.app.dependency_overrides.clear()


@contextmanager
def _client_with_reviewer(monkeypatch, *, failure: Exception | None = None):
    """A client whose reviewer dependency is satisfied.

    When `failure` is given, the route's project-authorization seam raises it:
    an HTTPException is handled inside ExceptionMiddleware (CORS outside it);
    a RuntimeError is unhandled and reaches ServerErrorMiddleware (CORS does not).
    """
    main.app.dependency_overrides[main.require_reviewer] = (
        lambda: SimpleNamespace(user_id="u-1")
    )
    if failure is not None:
        def _raise(_project_id, _reviewer):
            raise failure

        monkeypatch.setattr(main, "_authorized_project", _raise)

    with TestClient(main.app, raise_server_exceptions=False) as client:
        yield client


def test_allowed_origin_success_response_has_cors():
    with TestClient(main.app, raise_server_exceptions=False) as client:
        response = client.get("/health", headers={"Origin": ALLOWED})

    assert response.status_code == 200
    assert response.headers.get("access-control-allow-origin") == ALLOWED
    assert "origin" in response.headers.get("vary", "").lower()


def test_allowed_origin_401_has_cors():
    with TestClient(main.app, raise_server_exceptions=False) as client:
        response = client.get(REVIEW_PATH, headers={"Origin": ALLOWED})

    assert response.status_code == 401
    assert response.headers.get("access-control-allow-origin") == ALLOWED


def test_allowed_origin_403_has_cors(monkeypatch):
    failure = HTTPException(
        status_code=403,
        detail={"refusal": "TEST_FORBIDDEN", "reason": "not the owner"},
    )
    with _client_with_reviewer(monkeypatch, failure=failure) as client:
        response = client.get(REVIEW_PATH, headers={"Origin": ALLOWED})

    assert response.status_code == 403
    assert response.headers.get("access-control-allow-origin") == ALLOWED


def test_allowed_origin_handled_500_has_cors(monkeypatch):
    failure = HTTPException(
        status_code=500,
        detail={"refusal": "TEST_HANDLED_500", "reason": "handled by the route"},
    )
    with _client_with_reviewer(monkeypatch, failure=failure) as client:
        response = client.get(REVIEW_PATH, headers={"Origin": ALLOWED})

    assert response.status_code == 500
    assert response.headers.get("access-control-allow-origin") == ALLOWED


def test_allowed_origin_unhandled_500_has_cors(monkeypatch):
    with _client_with_reviewer(
        monkeypatch, failure=RuntimeError("SENTINEL-UNHANDLED")
    ) as client:
        response = client.get(REVIEW_PATH, headers={"Origin": ALLOWED})

    assert response.status_code == 500
    assert response.headers.get("access-control-allow-origin") == ALLOWED
    assert "origin" in response.headers.get("vary", "").lower()
    assert response.json() == {"detail": GENERIC_DETAIL}


def test_disallowed_origin_unhandled_500_has_no_cors(monkeypatch):
    with _client_with_reviewer(
        monkeypatch, failure=RuntimeError("SENTINEL-UNHANDLED")
    ) as client:
        response = client.get(REVIEW_PATH, headers={"Origin": DISALLOWED})

    assert response.status_code == 500
    assert response.headers.get("access-control-allow-origin") is None
    assert "origin" not in response.headers.get("vary", "").lower()


def test_unhandled_500_response_leaks_no_exception_detail(monkeypatch):
    sentinel = "SENTINEL-UNHANDLED /internal/secret/path"
    with _client_with_reviewer(
        monkeypatch, failure=RuntimeError(sentinel)
    ) as client:
        response = client.get(REVIEW_PATH, headers={"Origin": ALLOWED})

    assert response.status_code == 500
    body = response.text
    assert "SENTINEL-UNHANDLED" not in body
    assert "RuntimeError" not in body
    assert "Traceback" not in body
    assert "/internal/secret/path" not in body
    assert response.json() == {"detail": GENERIC_DETAIL}


def test_preflight_behaviour_is_unchanged():
    headers = {
        "Origin": ALLOWED,
        "Access-Control-Request-Method": "GET",
        "Access-Control-Request-Headers": "authorization",
    }
    with TestClient(main.app, raise_server_exceptions=False) as client:
        allowed = client.options(REVIEW_PATH, headers=headers)
        disallowed = client.options(
            REVIEW_PATH, headers={**headers, "Origin": DISALLOWED}
        )

    assert allowed.status_code == 200
    assert allowed.headers.get("access-control-allow-origin") == ALLOWED
    assert "GET" in allowed.headers.get("access-control-allow-methods", "")
    assert "authorization" in allowed.headers.get("access-control-allow-headers", "").lower()

    assert disallowed.status_code == 400
    assert disallowed.headers.get("access-control-allow-origin") is None
