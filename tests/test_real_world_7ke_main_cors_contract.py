"""
STAGE 7K-E — CORS ON THE REAL APPLICATION.

WHAT THIS FILE IS

The contract between the deployed browser client and this API is not only its routes and the
`Authorization` header: it is also that a browser is ALLOWED to make the request at all.
`CORSMiddleware` decides that, and it acts ONLY on a request that carries an `Origin` — which
is why no other test in this repository can see a CORS misconfiguration. Every one of them
drives the app without an `Origin`, so a wrong origin list breaks every browser request with
an opaque console error while the whole backend suite stays green.

This file drives `app.main` WITH an `Origin`, which is the one thing the others do not do.

WHAT IS REAL, AND WHAT IS ONLY CONFIGURED

    REAL     `app.main`, its real `CORSMiddleware`, its real route table, and the real
             preflight handling Starlette performs.

    SYNTHETIC the configuration VALUES. `app.config` reads its environment at IMPORT time,
             so the application is imported under a placeholder Supabase URL and key — the
             repository's own `.env` is neither read nor needed here. `ALLOWED_ORIGINS` is
             pinned explicitly rather than left to the environment, so the contract is
             asserted against a known value on any machine.

WHAT THIS FILE DOES NOT CLAIM

It says NOTHING about the origins configured on the deployed service. Railway's environment
is not read and cannot be read from here. What is proven is that the middleware honours the
origins it is given, and that the configuration's own fallback is the frontend's origin.
Whether the deployed process carries that value is a separate question, and this file does
not answer it.

It makes no outbound connection. `fastapi.testclient.TestClient` drives the app over an
in-process ASGI transport, and `deny_live_io` refuses any socket the process might otherwise
open.
"""
from __future__ import annotations

import pathlib

import pytest

from tests import production_review_auth as auth

REPO = pathlib.Path(__file__).resolve().parent.parent

#: The origin the frontend is deployed at, and the fallback `app/config.py` uses when
#: `ALLOWED_ORIGINS` is unset.
DEPLOYED_ORIGIN = "https://steelspec.vercel.app"

#: An origin nobody configured. It must never be allowed, whatever else changes.
UNLISTED_ORIGIN = "https://not-a-steelspec-origin.example"

PROJECT = "11111111-2222-4333-8444-555555555555"
REVIEW_PATH = f"/production/review/{PROJECT}/review"

#: The two headers `src/lib/review.ts` puts on a cross-origin call: `Authorization` on
#: every request, `Content-Type` on the two writes.
REQUESTED_HEADERS = "authorization,content-type"


# ======================================================================================
# The application, imported under synthetic configuration.
# ======================================================================================
@pytest.fixture(scope="module")
def production():
    """`app.main` under synthetic configuration, with the deployed origin pinned.

    `synthetic_production()` imports the application under a placeholder Supabase URL and
    key, evicting any cached `app.*` module first so the import cannot inherit a module
    built with real credentials, and restores the process exactly afterwards — so this file
    neither loads the repository's `.env` nor leaves a module behind for a later suite.
    """
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("ALLOWED_ORIGINS", DEPLOYED_ORIGIN)
        with auth.synthetic_production() as namespace:
            yield namespace


@pytest.fixture(scope="module")
def client(production):
    from fastapi.testclient import TestClient

    return TestClient(production.main.app)


@pytest.fixture(autouse=True)
def _no_outbound_connection(monkeypatch):
    """Whatever a test here is asked to do, it may not open a socket."""
    auth.deny_live_io(monkeypatch)


def preflight(client, origin, *, method="POST", headers=REQUESTED_HEADERS):
    """The request a browser sends before a cross-origin call, made explicitly."""
    return client.options(
        REVIEW_PATH,
        headers={
            "Origin": origin,
            "Access-Control-Request-Method": method,
            "Access-Control-Request-Headers": headers,
        },
    )


# ======================================================================================
# A. THE PREFLIGHT — the gate a browser applies before the real request is sent
# ======================================================================================
class TestPreflight:
    def test_a_preflight_from_the_deployed_origin_is_allowed(self, client):
        response = preflight(client, DEPLOYED_ORIGIN)
        assert response.status_code == 200
        assert response.headers.get("access-control-allow-origin") == DEPLOYED_ORIGIN

    def test_the_preflight_permits_the_two_headers_the_client_sends(self, client):
        """A preflight that does not permit `Authorization` fails the request in the browser
        before it is ever sent — the server would never see it, so nothing server-side could
        report it."""
        response = preflight(client, DEPLOYED_ORIGIN)
        allowed = (response.headers.get("access-control-allow-headers") or "").lower()
        assert "authorization" in allowed, allowed
        assert "content-type" in allowed, allowed

    def test_the_preflight_permits_both_methods_the_client_uses(self, client):
        """The read is a GET; opening and resolving are POSTs. A method missing here breaks
        that half of the page and nothing else, which is exactly the kind of failure that
        hides behind "the review sometimes does not load"."""
        for method in ("GET", "POST"):
            response = preflight(client, DEPLOYED_ORIGIN, method=method)
            allowed = (response.headers.get("access-control-allow-methods") or "").upper()
            assert method in allowed, (method, allowed)

    def test_an_unlisted_origin_is_not_allowed(self, client):
        """No allow-origin header is the browser-visible fact: with it absent the browser
        refuses to hand the response to the page."""
        response = preflight(client, UNLISTED_ORIGIN)
        assert response.headers.get("access-control-allow-origin") is None
        assert response.status_code >= 400

    def test_credentials_are_not_permitted(self, client):
        """This API authenticates from the `Authorization` header and never from a cookie,
        so it must not invite a credentialed cross-origin call. Nothing sets
        `allow_credentials`."""
        response = preflight(client, DEPLOYED_ORIGIN)
        assert response.headers.get("access-control-allow-credentials") in (None, "false")


# ======================================================================================
# B. THE REQUEST A BROWSER ACTUALLY MAKES
#
# The preflight is only the gate. What the page reads is this response, and it has to be
# readable: a 401 the page cannot see is indistinguishable from the service being down.
# ======================================================================================
class TestSimpleRequest:
    def test_a_real_route_carries_cors_headers_for_the_deployed_origin(self, client):
        """A GET with an `Origin` and no token is a 401 — and it must be a READABLE 401.
        `review.ts` turns a reachable refusal into a stated one; without these headers the
        browser hides the status and the page can only say it could not be reached."""
        response = client.get(REVIEW_PATH, headers={"Origin": DEPLOYED_ORIGIN})
        assert response.status_code == 401
        assert response.headers.get("access-control-allow-origin") == DEPLOYED_ORIGIN

    def test_an_unlisted_origin_gets_no_allow_origin_on_a_real_route(self, client):
        response = client.get(REVIEW_PATH, headers={"Origin": UNLISTED_ORIGIN})
        assert response.headers.get("access-control-allow-origin") is None


# ======================================================================================
# C. THE CONFIGURATION ITSELF
# ======================================================================================
class TestConfiguration:
    def test_the_configured_origins_are_explicit_and_never_a_wildcard(self, production):
        """A wildcard would allow any site to read this API with a user's token. The list is
        a list of origins, and the frontend's own is one of them."""
        configured = list(production.config.ALLOWED_ORIGINS)
        assert configured, "an empty origin list would refuse every browser request"
        assert "*" not in configured
        assert DEPLOYED_ORIGIN in configured

    def test_the_configurations_own_fallback_is_the_frontend_origin(self):
        """A deployment that never sets `ALLOWED_ORIGINS` gets the fallback in
        `app/config.py`, so that fallback is part of the contract and is pinned here. It is
        read from the source because the module has already been imported with a value and
        cannot be asked what it would have defaulted to."""
        source = (REPO / "app" / "config.py").read_text(encoding="utf-8")
        assert f'os.environ.get("ALLOWED_ORIGINS", "{DEPLOYED_ORIGIN}")' in source
