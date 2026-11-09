#!/usr/bin/env python3
"""Stage 8C.1 — mint a SYNTHETIC service token for the local disposable REST surface.

WHY THIS EXISTS
===============
PostgREST authorises a request from the `role` claim of the bearer JWT it is given, and the
Supabase Python client sends whatever key it was constructed with as BOTH `apikey` and
`Authorization: Bearer …`. So a local run needs a token that PostgREST will accept and whose
`role` is the one the migration grants — `service_role`.

It is signed HS256 with the SAME secret the REST server was started with, read from the secret
file `00_preflight.sh` generated. Both sides read that file's contents verbatim as the key, so
they cannot disagree.

WHAT IT NEVER DOES
==================
It does not print the secret or the token. The token goes to `--out` (mode 0600) and the caller
reads it from there, which keeps it out of command arguments, shell history and logs. It uses
only the standard library: no new dependency.

THE HONEST LIMIT
================
This is a synthetic credential for a loopback-only, disposable REST server. It confers nothing
anywhere else, and it is not, and must never become, a production key.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import hmac
import json
import os
import secrets
import sys
import time


def _b64url(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def read_or_create_secret(path: str) -> str:
    """The hex secret at `path`, generated with restrictive permissions if absent."""
    if os.path.exists(path):
        with open(path, encoding="ascii") as handle:
            secret = handle.read().strip()
        if len(secret) < 32:
            raise SystemExit(f"the secret at {path} is too short to be the one in use")
        return secret
    directory = os.path.dirname(os.path.abspath(path)) or "."
    os.makedirs(directory, exist_ok=True)
    secret = secrets.token_hex(32)
    # Open with 0600 FROM THE START: never create it world-readable and narrow it afterwards.
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "w", encoding="ascii") as handle:
        handle.write(secret)
    return secret


def mint(secret: str, role: str, ttl: int, issuer: str) -> str:
    header = {"alg": "HS256", "typ": "JWT"}
    now = int(time.time())
    payload = {"role": role, "iss": issuer, "iat": now, "exp": now + int(ttl)}
    signing_input = (
        f"{_b64url(json.dumps(header, separators=(',', ':')).encode())}."
        f"{_b64url(json.dumps(payload, separators=(',', ':')).encode())}"
    )
    signature = hmac.new(
        secret.encode("ascii"), signing_input.encode("ascii"), hashlib.sha256
    ).digest()
    return f"{signing_input}.{_b64url(signature)}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--secret-file", required=True, help="the shared HS256 secret")
    parser.add_argument("--out", required=True, help="where to write the token (mode 0600)")
    parser.add_argument("--role", default="service_role", help="the JWT `role` claim")
    parser.add_argument("--ttl", type=int, default=3600, help="seconds until `exp`")
    parser.add_argument("--issuer", default="steelspec-8c1", help="the `iss` claim")
    args = parser.parse_args(argv)

    secret = read_or_create_secret(args.secret_file)
    token = mint(secret, args.role, args.ttl, args.issuer)

    descriptor = os.open(args.out, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "w", encoding="ascii") as handle:
        handle.write(token)

    # Deliberately says nothing about the secret or the token itself.
    print(f"  minted a synthetic token for role '{args.role}' (exp in {args.ttl}s) → {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
