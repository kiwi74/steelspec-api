"""
STAGE 7K-G — THE LEGACY REVIEW UI IS NOT REACHABLE UNLESS A DEPLOYMENT ASKS FOR IT.

WHAT THIS FILE IS

`/review` is the 7AN review UI: an in-process slice with NO authentication whose six routes
sit outside the J19 boundary every `/production/review/...` route passes through. It is
inert only because nothing in the service ever binds a session to it — a property of what is
CURRENTLY CALLED, not of the routes themselves. This file proves the gate that replaces that
accident with a rule: the mount exists only when a deployment explicitly opts in, and the
safe state is the DEFAULT one.

WHAT IS REAL, AND WHAT IS ONLY CONFIGURED

    REAL     `app.main`, its route table, its middleware, the mount decision, and the real
             request handling of both the legacy paths and the authenticated ones.

    SYNTHETIC the configuration VALUES. The application is imported through
             `synthetic_production()` — a placeholder Supabase URL and key — so the
             repository's own `.env` is neither read nor needed, and every `app.*` module is
             put back exactly as it was found when the context exits.

WHAT THIS FILE DOES NOT CLAIM

Nothing here says the DEPLOYED process has the opt-in unset; that is a property of Railway's
environment, which is not read here. What is proven is that this application does not mount
the surface unless it is asked to, and that the authenticated review routes are identical
either way.

No outbound connection is made: `TestClient` drives the app over an in-process ASGI
transport, and `deny_live_io` refuses any socket the process might otherwise open.
"""
from __future__ import annotations

import contextlib
import os
import pathlib
import subprocess
import sys

import pytest
from fastapi.testclient import TestClient
from starlette.routing import Mount

from tests import production_review_auth as auth

REPO = pathlib.Path(__file__).resolve().parent.parent

#: The six routes `app/review_ui/web.py` declares, by the address a caller would use. Each
#: is a genuine request, not a string: "not registered" is asserted by asking for it.
LEGACY_ROUTES = (
    ("GET", "/review/"),
    ("GET", "/review/connections/CN-1"),
    ("POST", "/review/connections/CN-1/resolve"),
    ("POST", "/review/refresh"),
    ("GET", "/review/pages"),
    ("POST", "/review/pages/1/retry"),
)

#: The deployed opt-in value. It is the ONLY one that enables the mount.
ENABLING_VALUE = "true"

#: Values that must NOT enable it. A permissive truthiness test would enable the surface on
#: several of these — which is the whole reason the check is an equality against one value.
NON_ENABLING_VALUES = ("", " ", "1", "0", "yes", "on", "false", "no", "enable", "TRUE!")

#: Paths under the authenticated boundary, asserted explicitly so that "unchanged" means a
#: named route with a named method rather than merely "the same set as before".
AUTHENTICATED_ROUTES = (
    ("GET", "/production/review/{project_id}/review"),
    ("POST", "/production/review/{project_id}/open"),
    ("POST", "/production/review/{project_id}/connections/{package_id}/resolve"),
    ("GET", "/production/review/{project_id}/workflow"),
)

PROJECT = "11111111-2222-4333-8444-555555555555"


# ======================================================================================
# The application, imported under synthetic configuration only.
# ======================================================================================
@contextlib.contextmanager
def application_under(review_ui_enabled):
    """`app.main` imported with `REVIEW_UI_ENABLED` set to `review_ui_enabled`.

    `None` means the variable is ABSENT — the state of a deployment that never sets it, and
    the state this milestone is about. The value is set before the import because both
    `app.config` and the mount decision are read at import time, and `synthetic_production()`
    evicts any cached `app.*` module first so the import cannot inherit an application built
    under a different answer.
    """
    with pytest.MonkeyPatch.context() as patch:
        if review_ui_enabled is None:
            patch.delenv("REVIEW_UI_ENABLED", raising=False)
        else:
            patch.setenv("REVIEW_UI_ENABLED", review_ui_enabled)
        with auth.synthetic_production() as namespace:
            yield namespace


@pytest.fixture()
def app_without_the_flag():
    """The application as a deployment that never opted in gets it."""
    with application_under(None) as namespace:
        yield namespace.main.app


@pytest.fixture()
def app_with_the_flag():
    """The application as a deployment that set `REVIEW_UI_ENABLED=true` gets it."""
    with application_under(ENABLING_VALUE) as namespace:
        yield namespace.main.app


@pytest.fixture(autouse=True)
def _no_outbound_connection(monkeypatch):
    """Whatever a test here is asked to do, it may not open a socket."""
    auth.deny_live_io(monkeypatch)


def _mount_paths(application) -> list[str]:
    return [route.path for route in application.routes if isinstance(route, Mount)]


def _declared(application) -> set[tuple[str, str]]:
    return {
        (method, route.path)
        for route in application.routes
        for method in (getattr(route, "methods", None) or ())
    }


# ======================================================================================
# A. DISABLED BY DEFAULT — the state a deployment gets without asking
# ======================================================================================
class TestDisabledByDefault:
    def test_the_legacy_application_is_not_mounted(self, app_without_the_flag):
        assert _mount_paths(app_without_the_flag) == []

    def test_the_review_path_is_not_found(self, app_without_the_flag):
        assert TestClient(app_without_the_flag).get("/review/").status_code == 404

    @pytest.mark.parametrize("method,path", LEGACY_ROUTES, ids=[p for _, p in LEGACY_ROUTES])
    def test_no_legacy_route_is_reachable(self, app_without_the_flag, method, path):
        """Each of the six is asked for by its real address. A 404 for every one of them is
        the property that matters: not "the UI refuses", but "there is nothing here"."""
        response = TestClient(app_without_the_flag).request(method, path)
        assert response.status_code == 404

    @pytest.mark.parametrize("value", NON_ENABLING_VALUES)
    def test_a_value_that_is_not_the_opt_in_leaves_it_disabled(self, value):
        with application_under(value) as namespace:
            assert _mount_paths(namespace.main.app) == []
            assert TestClient(namespace.main.app).get("/review/").status_code == 404


# ======================================================================================
# B. THE EXPLICIT OPT-IN — what a deployment that asks for it gets
# ======================================================================================
class TestExplicitOptIn:
    def test_the_legacy_application_is_mounted(self, app_with_the_flag):
        assert _mount_paths(app_with_the_flag) == ["/review"]

    @pytest.mark.parametrize("method,path", LEGACY_ROUTES, ids=[p for _, p in LEGACY_ROUTES])
    def test_every_legacy_route_is_reachable_again(self, app_with_the_flag, method, path):
        """All six exist once the opt-in is stated. Each answers with the session layer's
        own "nothing is bound" page — which is the second half of the guarantee: opting in
        makes the surface REACHABLE, and nothing else makes it bound."""
        response = TestClient(app_with_the_flag).request(method, path)
        assert response.status_code == 200

    @pytest.mark.parametrize("value", (ENABLING_VALUE, "TRUE", " true ", "TrUe"))
    def test_the_opt_in_is_read_case_insensitively_and_trimmed(self, value):
        with application_under(value) as namespace:
            assert _mount_paths(namespace.main.app) == ["/review"]


# ======================================================================================
# C. THE AUTHENTICATED REVIEW ROUTES ARE NOT AFFECTED
#
# The mount and the J19 boundary are independent: `/production/review/...` is declared on
# `app` itself, not on the sub-application. These tests hold that to a named route and
# method rather than to a set comparison alone.
# ======================================================================================
class TestTheAuthenticatedRoutesAreUnaffected:
    @pytest.mark.parametrize("method,path", AUTHENTICATED_ROUTES)
    def test_the_production_route_is_registered_without_the_flag(
        self, app_without_the_flag, method, path
    ):
        assert (method, path) in _declared(app_without_the_flag)

    @pytest.mark.parametrize("method,path", AUTHENTICATED_ROUTES)
    def test_the_production_route_is_registered_with_the_flag(
        self, app_with_the_flag, method, path
    ):
        assert (method, path) in _declared(app_with_the_flag)

    def test_the_flag_changes_nothing_under_the_production_boundary(self):
        """Every route whose path is under `/production/` is identical either way — the
        mount adds a route and alters nothing that already existed."""
        with application_under(None) as off:
            without = {r for r in _declared(off.main.app) if r[1].startswith("/production/")}
        with application_under(ENABLING_VALUE) as on:
            with_flag = {r for r in _declared(on.main.app) if r[1].startswith("/production/")}
        assert without == with_flag
        assert without, "the production boundary must not be empty, or this proves nothing"

    def test_the_read_route_still_requires_a_credential_without_the_flag(
        self, app_without_the_flag
    ):
        """Registered is not the same as reachable: the J19 boundary is what stands in front
        of it, and the gate does not touch it."""
        response = TestClient(app_without_the_flag).get(
            f"/production/review/{PROJECT}/review"
        )
        assert response.status_code == 401


# ======================================================================================
# D. NO CONFIGURATION IS LEFT BEHIND
# ======================================================================================
class TestNothingIsLeftBehind:
    def test_the_opt_in_does_not_leak_into_the_environment(self):
        """The import decision is made from the environment, so a test that sets it must put
        it back — otherwise a later module would inherit an opt-in it never asked for, and
        the gate would appear to be broken in the direction that matters."""
        before = os.environ.get("REVIEW_UI_ENABLED")
        with application_under(ENABLING_VALUE):
            assert os.environ["REVIEW_UI_ENABLED"] == ENABLING_VALUE
        assert os.environ.get("REVIEW_UI_ENABLED") == before

    def test_a_module_imported_under_the_flag_is_not_left_cached(self):
        """An application module built with the mount would otherwise be handed to whatever
        imports `app.main` next, and the gate would depend on test order."""
        before = {name: module for name, module in sys.modules.items()
                  if name == "app" or name.startswith("app.")}
        with application_under(ENABLING_VALUE):
            pass
        assert {name: module for name, module in sys.modules.items()
                if name == "app" or name.startswith("app.")} == before


# ======================================================================================
# E. THE DECISIVE FORM — A GENUINELY CLEAN PROCESS
#
# Everything above reasons within one interpreter, where a module could in principle be
# left cached. This spawns a fresh one with nothing monkeypatched: the application exactly
# as a deployment that never opted in gets it, and the authenticated read route present
# beside it so the absence is demonstrably a gate rather than a broken import.
# ======================================================================================
def test_a_clean_interpreter_without_the_opt_in_has_no_mount():
    script = (
        "import os\n"
        f"os.environ['SUPABASE_URL'] = {auth.PLACEHOLDER_URL!r}\n"
        f"os.environ['SUPABASE_SERVICE_ROLE_KEY'] = {auth.PLACEHOLDER_KEY!r}\n"
        "os.environ.pop('REVIEW_UI_ENABLED', None)\n"
        "from app.main import app\n"
        "paths = {r.path for r in app.routes}\n"
        "assert '/health' in paths, paths\n"
        "assert '/production/review/{project_id}/review' in paths, paths\n"
        "assert '/review' not in paths, paths\n"
        "print('7KG-NO-MOUNT-OK')\n"
    )
    completed = subprocess.run(
        [sys.executable, "-c", script], cwd=REPO, capture_output=True, text=True,
    )
    assert completed.returncode == 0, completed.stderr
    assert "7KG-NO-MOUNT-OK" in completed.stdout
