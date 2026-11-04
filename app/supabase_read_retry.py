"""Bounded retry for transient transport failures on read-only PostgREST requests.

WHY THIS EXISTS
===============
`app.supabase_client` creates ONE process-wide Supabase client. Its PostgREST
sub-client is one long-lived ``httpx.Client`` (HTTP/2, 120 s timeout) whose connection
pool is reused by every read in the process. Supabase's edge can close an idle
connection; when a read then reuses that pooled connection, httpcore raises
``httpx.RemoteProtocolError: Server disconnected`` before any response exists. The
failure is per-connection and intermittent: the pool discards the broken connection,
so the next request usually succeeds. That is the production failure this transport
bounds.

Not a generic retry
===================
* Only ``GET`` requests to the PostgREST API (``/rest/v1/``) are retried. Writes
  (POST/PATCH/DELETE), authentication, storage and function requests pass straight
  through untouched.
* Only transport exceptions that are transient are retried. A PostgREST error is an
  HTTP response and never reaches this path, so schema errors, bad requests and
  authentication refusals are never retried.
* At most two attempts after the initial attempt (three in total), with a short fixed
  backoff.
* The final failure is re-raised unchanged: a persistent failure is still a failure,
  with the same type and message the caller already handles.

PostgREST's own ``send_with_retry`` does not cover this case: it retries only requests
that RECEIVED HTTP 503/520, and it never sees an exception raised by the transport
before a response exists.
"""
from __future__ import annotations

import logging
import time

import httpx

logger = logging.getLogger(__name__)

#: The PostgREST API's path. Reads are served below it.
POSTGREST_READ_PATH = "/rest/v1/"

#: Maximum attempts AFTER the initial one.
MAX_RETRIES = 2

#: Short fixed backoff before each retry. Bounded and predictable.
RETRY_DELAYS_SECONDS = (0.1, 0.2)

#: Transport failures that can be transient. Excluded deliberately:
#: ``LocalProtocolError``, ``UnsupportedProtocol`` and ``ProxyError`` (configuration
#: or programming errors), and every non-transport exception.
TRANSIENT_TRANSPORT_ERRORS = (
    httpx.RemoteProtocolError,
    httpx.ConnectError,
    httpx.ConnectTimeout,
    httpx.ReadTimeout,
    httpx.WriteTimeout,
    httpx.PoolTimeout,
    httpx.ReadError,
    httpx.WriteError,
)


def _is_postgrest_read(request: httpx.Request) -> bool:
    """True only for a GET to the PostgREST API — never for a write or another service."""
    return request.method == "GET" and POSTGREST_READ_PATH in request.url.path


class RetryingPostgrestReadTransport(httpx.BaseTransport):
    """Wrap an httpx transport and bound transient failures on PostgREST GETs."""

    def __init__(
        self,
        transport: httpx.BaseTransport,
        *,
        retries: int = MAX_RETRIES,
        delays: tuple[float, ...] = RETRY_DELAYS_SECONDS,
    ) -> None:
        if retries < 0:
            raise ValueError("retries must not be negative")
        if len(delays) < retries:
            raise ValueError("a delay is required for every retry")
        self._transport = transport
        self._retries = retries
        self._delays = tuple(delays)

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        if not _is_postgrest_read(request):
            return self._transport.handle_request(request)

        for attempt in range(self._retries + 1):
            try:
                return self._transport.handle_request(request)
            except TRANSIENT_TRANSPORT_ERRORS as error:
                if attempt == self._retries:
                    raise
                logger.warning(
                    "SteelSpec PostgREST read retried after transient transport "
                    "failure: %s (attempt %d of %d)",
                    type(error).__name__,
                    attempt + 1,
                    self._retries,
                )
                time.sleep(self._delays[attempt])

        # The loop either returns or raises; this is unreachable and states that.
        raise AssertionError("unreachable retry loop")  # pragma: no cover

    def close(self) -> None:
        """Close the wrapped transport, so shutting the client down releases its pool."""
        self._transport.close()
