"""Focused tests for the bounded PostgREST read retry.

The transport is exercised through a real ``httpx.Client`` and a scripted inner
transport, so the tests pin the behaviour a production read sees: transient
transport failures before a response are retried at most twice, writes and other
services are never retried, and a persistent failure is re-raised unchanged.

No database, Supabase, network or production service is reached.
"""
from __future__ import annotations

import httpx
import pytest

import app.supabase_read_retry as retry_module
from app.supabase_read_retry import RetryingPostgrestReadTransport

READ_URL = "https://tests.invalid/rest/v1/drawings?select=id"
STORAGE_URL = "https://tests.invalid/storage/v1/object/drawing-pages/page.png"


class _ScriptedTransport(httpx.BaseTransport):
    """Answer each request with the next scripted outcome: a Response status or an exception."""

    def __init__(self, outcomes, *, payload=None):
        self._outcomes = list(outcomes)
        self._payload = {"ok": True} if payload is None else payload
        self.calls = 0
        self.requests: list[httpx.Request] = []

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        self.calls += 1
        self.requests.append(request)
        outcome = self._outcomes.pop(0)
        if isinstance(outcome, BaseException):
            raise outcome
        return httpx.Response(outcome, json=self._payload)


def _client(inner: _ScriptedTransport) -> httpx.Client:
    return httpx.Client(transport=RetryingPostgrestReadTransport(inner))


def test_transient_failure_once_is_retried_and_recovers(monkeypatch):
    sleeps: list[float] = []
    monkeypatch.setattr(retry_module.time, "sleep", sleeps.append)
    inner = _ScriptedTransport([httpx.RemoteProtocolError("Server disconnected"), 200])

    with _client(inner) as client:
        response = client.get(READ_URL)

    assert response.status_code == 200
    assert inner.calls == 2
    assert sleeps == [0.1]


def test_persistent_transient_failure_is_raised_after_two_retries(monkeypatch):
    sleeps: list[float] = []
    monkeypatch.setattr(retry_module.time, "sleep", sleeps.append)
    error = httpx.RemoteProtocolError("Server disconnected")
    inner = _ScriptedTransport([error, error, error])

    with _client(inner) as client:
        with pytest.raises(httpx.RemoteProtocolError) as raised:
            client.get(READ_URL)

    assert raised.value is error
    assert inner.calls == 3
    assert sleeps == [0.1, 0.2]


def test_write_is_never_retried(monkeypatch):
    sleeps: list[float] = []
    monkeypatch.setattr(retry_module.time, "sleep", sleeps.append)
    error = httpx.RemoteProtocolError("Server disconnected")
    inner = _ScriptedTransport([error, 200])

    with _client(inner) as client:
        with pytest.raises(httpx.RemoteProtocolError):
            client.post(READ_URL, json={"mark": "L1"})

    assert inner.calls == 1
    assert sleeps == []


def test_non_postgrest_read_is_never_retried(monkeypatch):
    sleeps: list[float] = []
    monkeypatch.setattr(retry_module.time, "sleep", sleeps.append)
    inner = _ScriptedTransport([httpx.RemoteProtocolError("Server disconnected")])

    with _client(inner) as client:
        with pytest.raises(httpx.RemoteProtocolError):
            client.get(STORAGE_URL)

    assert inner.calls == 1
    assert sleeps == []


def test_non_transient_exception_is_never_retried(monkeypatch):
    sleeps: list[float] = []
    monkeypatch.setattr(retry_module.time, "sleep", sleeps.append)
    inner = _ScriptedTransport([httpx.LocalProtocolError("malformed request")])

    with _client(inner) as client:
        with pytest.raises(httpx.LocalProtocolError):
            client.get(READ_URL)

    assert inner.calls == 1
    assert sleeps == []


def test_http_error_response_is_not_retried(monkeypatch):
    """Only transport exceptions are retried; PostgREST's own 503/520 policy is untouched."""
    sleeps: list[float] = []
    monkeypatch.setattr(retry_module.time, "sleep", sleeps.append)
    inner = _ScriptedTransport([503, 200])

    with _client(inner) as client:
        response = client.get(READ_URL)

    assert response.status_code == 503
    assert inner.calls == 1
    assert sleeps == []


def test_successful_read_is_not_retried(monkeypatch):
    sleeps: list[float] = []
    monkeypatch.setattr(retry_module.time, "sleep", sleeps.append)
    inner = _ScriptedTransport([200])

    with _client(inner) as client:
        assert client.get(READ_URL).status_code == 200

    assert inner.calls == 1
    assert sleeps == []


def test_the_production_postgrest_client_installs_the_transport():
    """The application's own PostgREST session is the wrapped one, with its settings kept."""
    import app.supabase_client as client_module

    session = client_module.supabase.postgrest.session
    assert isinstance(session._transport, RetryingPostgrestReadTransport)
    assert str(session.base_url).endswith("/rest/v1/")
    assert session.timeout == httpx.Timeout(120)
    assert session.follow_redirects is True


def test_a_real_postgrest_read_recovers_through_the_installed_client(monkeypatch):
    """The installed transport is reached by a real query builder, not only in isolation."""
    import app.supabase_client as client_module

    installed = client_module.supabase.postgrest.session._transport
    inner = _ScriptedTransport(
        [httpx.RemoteProtocolError("Server disconnected"), 200],
        payload=[{"id": "drawing-1"}],
    )
    monkeypatch.setattr(installed, "_transport", inner)
    monkeypatch.setattr(retry_module.time, "sleep", lambda _seconds: None)

    response = client_module.supabase.table("drawings").select("id").execute()

    assert inner.calls == 2
    assert response.data == [{"id": "drawing-1"}]
