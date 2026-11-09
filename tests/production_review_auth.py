"""
J19 test support — REAL ES256 tokens for the production review boundary.

This module is not a test module (pytest does not collect it): it is the shared
harness the J19 tests, and the J16/J17 HTTP tests, use to present an
AUTHENTICATED request to the production routes.

WHAT IS REAL HERE
=================
Everything except one substituted stage, and the substitution is the stage no
test in this repository can perform:

  * REAL asymmetric key. A genuine NIST P-256 (ES256) key pair is generated for
    the test session with `cryptography`. Nothing is mocked about the algorithm.
  * REAL JWKS document. The private key's public half is published as a JWK with
    `alg: ES256`, `use: sig`, `kty: EC` and a `kid` — the same shape the SteelSpec
    project publishes at `/auth/v1/.well-known/jwks.json` — and verification
    selects the key by the token's own `kid` from that document.
  * REAL signature verification. `jwt.decode(..., algorithms=["ES256"])` checks
    the signature with the public key PyJWT derived from the JWKS entry. A token
    signed with any other key, or altered by a single byte, does not verify.
  * REAL claims. `iss`, `aud`, `role`, `sub` and `exp` are the claims Supabase
    Auth puts in a user access token, and the application's own rules about them
    are exercised as written.

  * SUBSTITUTED: the HTTP fetch of the JWKS endpoint. `JwksTokenVerifier` accepts
    a `key_for` callable so the key set can be supplied in-process; here it does
    the same work `PyJWKClient` does (look the token's `kid` up in the JWKS
    document and build the key from the JWK), against a document this module
    generated instead of one fetched over the network. A token whose `kid` is not
    in the document is refused, exactly as it would be in production. The
    published URL is still derived from the configured `SUPABASE_URL` by the
    production function, and a test asserts that derivation.

NOTHING HERE REACHES THE NETWORK, and no credential of the real project is read,
configured, held or printed: the keys are generated fresh, in memory, per test
session, and exist only to be verified against.

STAGE 7K-C3 adds the part of that claim a reader had to take on trust: `deny_live_io`
and `deny_live_clients` below make reaching a live service IMPOSSIBLE for a test that
asks for them, rather than merely absent from the list of things the test doubles. They
are opt-in; `install()` above is unchanged, so the files that already share it keep the
behaviour they were written against.

STAGE 7K-C5 adds the other half. Blocking a connection stops a test USING a service; it
does not stop the service's credential being LOADED, and J4's fixture — which exists to
read the live steel_sections catalogue — loads the repository's real `.env` into
`os.environ` and lets `app.supabase_client` build a service-role client from it.
`synthetic_production()` below imports the application under synthetic configuration
instead, so a test that needs no catalogue needs no credential. Also opt-in.
"""

from __future__ import annotations

import base64
import contextlib
import os
import sys
import time
import types

import jwt
from cryptography.hazmat.primitives.asymmetric import ec

from app.production_review.identity import (
    JwksTokenVerifier,
    supabase_issuer,
    supabase_jwks_url,
)

# The two claim values a Supabase Auth user token carries (see identity.py).
USER_ROLE = "authenticated"
USER_AUDIENCE = "authenticated"


def _b64(value: int, size: int) -> str:
    """One EC coordinate as an unpadded base64url JWK value."""
    return base64.urlsafe_b64encode(value.to_bytes(size, "big")).rstrip(b"=").decode("ascii")


def _jwk(public_key, *, kid: str) -> dict:
    numbers = public_key.public_numbers()
    return {
        "kty": "EC",
        "crv": "P-256",
        "x": _b64(numbers.x, 32),
        "y": _b64(numbers.y, 32),
        "alg": "ES256",
        "use": "sig",
        "kid": kid,
    }


class SigningKeys:
    """One generated ES256 key pair and the JWKS document that publishes it."""

    def __init__(self, kid: str = "j19-test-key"):
        self.kid = kid
        self.private_key = ec.generate_private_key(ec.SECP256R1())
        self.public_key = self.private_key.public_key()
        self.jwk = _jwk(self.public_key, kid=kid)
        self.jwks = {"keys": [self.jwk]}

    def key_for(self, token: str):
        """The JWK a token names, built from the JWKS document — or a refusal.

        This is what `PyJWKClient.get_signing_key_from_jwt` does with a fetched
        document: read the token's `kid`, find that entry, build the key. An
        unknown `kid` raises, so a token signed by a key this project does not
        publish cannot be verified.
        """
        header = jwt.get_unverified_header(token)
        kid = header.get("kid")
        for entry in self.jwks["keys"]:
            if entry["kid"] == kid:
                return jwt.PyJWK(entry).key
        raise jwt.InvalidKeyError(f"no key in the JWKS document has kid {kid!r}")


# The key set every test in a session verifies against, and a second, FOREIGN key
# that is never published — used to prove a token signed by a stranger is refused.
KEYS = SigningKeys()
FOREIGN = SigningKeys(kid="not-this-project")


class Tokens:
    """Tokens minted for one production application, and the verifier that reads them.

    Bound to the application's OWN configured issuer, so a token this object mints
    is a token the application accepts, and a token minted for any other issuer is
    refused.
    """

    def __init__(self, supabase_url: str):
        self.supabase_url = supabase_url
        self.issuer = supabase_issuer(supabase_url)
        self.jwks_url = supabase_jwks_url(supabase_url)
        self.keys = KEYS
        self.verifier = JwksTokenVerifier(self.jwks_url, key_for=KEYS.key_for)

    def claims(self, user_id: str = "reviewer-1", **overrides) -> dict:
        """A Supabase-shaped user token's claims, before any override."""
        claims = {
            "sub": user_id,
            "role": USER_ROLE,
            "aud": USER_AUDIENCE,
            "iss": self.issuer,
            "exp": int(time.time()) + 3600,
        }
        claims.update(overrides)
        return claims

    def token(
        self,
        user_id: str = "reviewer-1",
        *,
        key=None,
        kid: str | None = None,
        drop=(),
        **overrides,
    ) -> str:
        """An access token. `drop` removes claims (to mint a token without one) and
        `key`/`kid` sign with another key (to mint one this project did not issue)."""
        claims = self.claims(user_id, **overrides)
        for name in drop:
            claims.pop(name, None)
        signing_key = key if key is not None else self.keys.private_key
        headers = {"kid": kid if kid is not None else self.keys.kid}
        return jwt.encode(claims, signing_key, algorithm="ES256", headers=headers)

    def headers(self, user_id: str = "reviewer-1", **kwargs) -> dict:
        """The one credential the production routes read."""
        return {"Authorization": f"Bearer {self.token(user_id, **kwargs)}"}

    def foreign_token(self, user_id: str = "reviewer-1", **overrides) -> str:
        """A well-formed ES256 token signed by a key this project does not publish."""
        return self.token(
            user_id, key=FOREIGN.private_key, kid=FOREIGN.kid, **overrides,
        )


def install(monkeypatch, production) -> Tokens:
    """Points the application's token verifier at this session's test key set.

    ONE substitution, at the seam the module already exposes for it: the verifier
    the dependency asks for is the verifier that reads the generated JWKS. Every
    rule the application applies to a token — signature, algorithm, issuer,
    audience, role, subject, expiry — is the production rule, unmodified.
    """
    tokens = Tokens(production.main.SUPABASE_URL)
    monkeypatch.setattr(production.main, "identity_verifier", lambda: tokens.verifier)
    return tokens


def headers_for(project_row, **kwargs) -> dict:
    """The headers a request about `project_row` must carry to be authorized:
    a token whose subject IS that project's owner, issued by the configured issuer.

    Used by the J16/J17 HTTP tests, which drive one project at a time and must keep
    driving the same routes they always did — now with the credential every route
    requires.
    """
    import os

    return Tokens(os.environ["SUPABASE_URL"]).headers(project_row["user_id"], **kwargs)


# ======================================================================================
# STAGE 7K-C3 — DENY BY DEFAULT.
#
# A fixture doubles the seams it knows about, which makes a live call UNLIKELY: the list
# of seams is only as complete as the person who wrote it, and a route that grows a new
# read reaches the live client again without any test noticing. The two helpers below
# make it IMPOSSIBLE instead, and they are opt-in — nothing above changes behaviour.
# ======================================================================================


class NetworkAccessAttempted(BaseException):
    """A test tried to reach a live service.

    DELIBERATELY NOT AN `Exception`, and that is the entire reason this class exists. The
    production read path treats a failed read as an engineering state rather than a crash:
    `current_frame_wire` answers `FRAME_STATE_UNREADABLE` for ANY `Exception`, and
    `current_frame_rows_for_project` catches `Exception` and re-raises only what it judges
    to be a missing store. A guard built on `Exception` would therefore be absorbed by the
    very code it exists to guard, and the test would pass while the live call went out.

    `BaseException` is not caught by `except Exception`, so the attempt reaches pytest as
    the failure it is. Do not "correct" this to `Exception`.
    """


class _RefusingClient:
    """The live database client, replaced by a refusal.

    Every attribute resolves to the refusal, so using it in ANY way — `.table(...)`,
    `.storage`, `.rpc(...)`, or whatever a future client grows — fails loudly and names
    the seam the fixture forgot to double, instead of performing a request.
    """

    def __getattr__(self, name: str):
        # Dunders are left alone: `repr`, pickling and copy reach for them, and refusing
        # those would turn a formatting call into a "network" failure.
        if name.startswith("__"):
            raise AttributeError(name)
        raise NetworkAccessAttempted(
            f"a test used the live database client ({name!r}); this seam must be doubled"
        )


def deny_live_clients(monkeypatch, production) -> None:
    """Points EVERY binding of the shared service-role client at a refusal.

    One client object is bound to three independent names, and patching any one of them
    leaves the other two live:

        app.supabase_client.supabase               the source. Read LAZILY (inside the
                                                   function) by
                                                   project_coordinate_frame_repository._client()
                                                   and by
                                                   production_connection_review.review_store_client(),
                                                   so a patch here IS seen by them.
        app.main.supabase                          bound at import — app/main.py
        app.engineering_data.repository.supabase   bound at import — repository.py

    Call this BEFORE a fixture installs its own doubles. `monkeypatch` applies in call
    order, so a double set afterwards wins; every seam the fixture did NOT double then
    refuses rather than reaching the network.
    """
    import app.supabase_client as source

    sentinel = _RefusingClient()
    monkeypatch.setattr(source, "supabase", sentinel)
    monkeypatch.setattr(production.main, "supabase", sentinel)
    monkeypatch.setattr(production.repository, "supabase", sentinel)


def deny_live_io(monkeypatch) -> None:
    """Refuses every outbound connection attempt made by this test.

    `connect` is the chokepoint, not name resolution: `getaddrinfo` is reached by
    machinery that has nothing to do with this application, and blocking it would refuse
    calls that never leave the process. The refusal fires BEFORE a socket is opened, so
    nothing is resolved and no packet leaves the machine.

    `fastapi.testclient.TestClient` is unaffected — it drives the application through an
    in-process ASGI transport and opens no socket at all.
    """
    import socket

    def _refuse(*_args, **_kwargs):
        raise NetworkAccessAttempted(
            "a test attempted an outbound connection; the live service must be doubled"
        )

    monkeypatch.setattr(socket.socket, "connect", _refuse)
    monkeypatch.setattr(socket.socket, "connect_ex", _refuse)
    monkeypatch.setattr(socket, "create_connection", _refuse)


# ======================================================================================
# STAGE 7K-C5 — SYNTHETIC CONFIGURATION, FOR TESTS THAT NEED NO CATALOGUE.
#
# `app.config` READS ITS ENVIRONMENT AT IMPORT TIME and `app.supabase_client` builds a
# service-role client from what it finds. So "this test does not use the database" is not
# enough: importing the route module at all is what loads the credential. A test that
# needs the application but no live catalogue supplies its own configuration instead.
# ======================================================================================

#: Synthetic configuration: a placeholder URL and a JWT-SHAPED non-secret. They grant
#: access to nothing. They exist so `app.config`'s import-time reads succeed, and they are
#: the same published placeholders J4 falls back to when no `.env` is present.
PLACEHOLDER_URL = "https://placeholder.supabase.co"
PLACEHOLDER_KEY = (
    "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9."
    "eyJyb2xlIjoic2VydmljZV9yb2xlIiwiaXNzIjoic3VwYWJhc2UifQ.fake-test-signature"
)

#: The two keys `app/config.py` reads with `[...]` rather than `.get`, and so the only two
#: an import cannot proceed without. Everything else it reads has a default.
_REQUIRED_ENV = ("SUPABASE_URL", "SUPABASE_SERVICE_ROLE_KEY")


def _app_modules() -> list[str]:
    """Every `app` module currently in `sys.modules`."""
    return [name for name in sys.modules if name == "app" or name.startswith("app.")]


@contextlib.contextmanager
def synthetic_production():
    """Imports the application under SYNTHETIC configuration — never the repo's `.env`.

    Four things happen, in this order, and the order is the guarantee:

      1. SNAPSHOT the `app`/`app.*` module objects, and the two required keys, exactly as
         they are now.
      2. EVICT every `app`/`app.*` entry, so the import below cannot inherit a module that
         an earlier test — or a test module that imports `app.main` at COLLECTION time —
         built while real credentials were configured. Without this the import is a cache
         hit and the snapshot below would describe somebody else's configuration.
      3. OVERWRITE (never `setdefault`) both keys, so `app.config` cannot read a real value
         even when one is exported in the shell. `setdefault` would leave it in place and
         defeat the entire point.
      4. IMPORT the application. This is a genuine first import, under 2 and 3.

    Teardown deletes every `app`/`app.*` entry the import created and RESTORES the
    snapshot, leaving the process exactly as it was found — including removing keys that
    were absent before. That restore is what keeps this from reaching beyond its own
    module: `tests/test_smoke_imports.py` is collected LAST and its import failures are
    honest ones, so a module left cached under synthetic configuration would silently
    turn those failures into passes. Restoring the saved objects (rather than deleting
    only what was added) also preserves module identity for any earlier test module that
    holds a direct reference to `app.main`.

    Yields a namespace: `main`, `repository`, `config`, and `live_config` (always False —
    nothing here is live, and a caller must not be able to read it as if it were).
    """
    saved_env = {key: os.environ.get(key) for key in _REQUIRED_ENV}
    saved_modules = {name: sys.modules[name] for name in _app_modules()}
    for name in saved_modules:
        del sys.modules[name]
    os.environ["SUPABASE_URL"] = PLACEHOLDER_URL
    os.environ["SUPABASE_SERVICE_ROLE_KEY"] = PLACEHOLDER_KEY
    try:
        import app.config as config
        import app.engineering_data.repository as repository
        import app.main as main

        yield types.SimpleNamespace(
            main=main,
            repository=repository,
            config=config,
            live_config=False,
        )
    finally:
        # Runs even when an import above raised: the eviction and the overwrite have
        # already happened by then, so both must be undone by the same path.
        for name in _app_modules():
            del sys.modules[name]
        sys.modules.update(saved_modules)
        for key, value in saved_env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
