"""
Server-side Supabase client using the service_role key.
This bypasses Row Level Security — it's how the backend writes
extracted data on behalf of whichever user uploaded the file.
NEVER expose this key to the frontend.
"""
import httpx
from supabase import create_client, Client
from app.config import SUPABASE_URL, SUPABASE_SERVICE_ROLE_KEY
from app.supabase_read_retry import RetryingPostgrestReadTransport

supabase: Client = create_client(SUPABASE_URL, SUPABASE_SERVICE_ROLE_KEY)

# One process-wide PostgREST client means one long-lived connection pool. Supabase's edge
# can close an idle pooled connection; the next READ that reuses it raises
# `httpx.RemoteProtocolError: Server disconnected` before any response exists. Bound that
# one read-only failure: retry a PostgREST GET at most twice, with a short fixed backoff.
# Writes, auth, storage and non-transport errors are untouched, and the final failure is
# re-raised unchanged. The replacement session carries the SAME URL, headers, timeout,
# redirect and HTTP/2 settings the PostgREST client was created with.
_postgrest_session = supabase.postgrest.session
supabase.postgrest.session = httpx.Client(
    base_url=_postgrest_session.base_url,
    headers=_postgrest_session.headers,
    timeout=_postgrest_session.timeout,
    follow_redirects=_postgrest_session.follow_redirects,
    transport=RetryingPostgrestReadTransport(httpx.HTTPTransport(http2=True)),
)
_postgrest_session.close()
