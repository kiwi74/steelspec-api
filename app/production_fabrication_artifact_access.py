"""M1.38 — SECURE, PROJECT-SCOPED FABRICATION ARTIFACT ACCESS.

WHAT THIS MODULE IS
===================
One read-only resolution of a generated fabrication PDF from a project's RECORDED
review item, plus one short-lived signed URL minted with the server's own storage
client. It adds no bucket, no table, no column, no migration and no write.

WHY IT DERIVES THE PATH AND DOES NOT TRUST ONE
==============================================
Live `connection_review_items` does not carry the M67H durable columns, so there
is no stored `durable_artifact_path` to read. What IS recorded is the review item
itself: project, review revision, review package, connection, review instance,
output status and verification status. The upload path is deterministic from
those identifiers (`connection_artifact_segment` + `durable_object_path`), so
the server re-derives exactly the object the upload wrote.

No part of the request reaches the bucket, the path or the key. The caller names
a revision, a package and (optionally) a connection; the server resolves the row
for the authorised project and derives the rest.

WHAT IT REFUSES
===============
    FABRICATION_ARTIFACT_INPUT_REFUSED          malformed selector
    FABRICATION_ARTIFACT_NOT_FOUND              no item for this project/revision/package
    FABRICATION_ARTIFACT_AMBIGUOUS              more than one item for the selector
    FABRICATION_ARTIFACT_CONNECTION_MISMATCH    the named connection is not the recorded one
    FABRICATION_ARTIFACT_NOT_GENERATED          the recorded output is not GENERATED
    FABRICATION_ARTIFACT_NOT_VERIFIED           the recorded output is not VERIFIED
    FABRICATION_ARTIFACT_INSTANCE_INCONSISTENT  item and snapshot disagree about the instance
    FABRICATION_ARTIFACT_IDENTITY_REFUSED       a recorded identifier is not a safe path segment
    FABRICATION_ARTIFACT_PATH_REFUSED           the derived path is not this project's object
    FABRICATION_ARTIFACT_OBJECT_MISSING         no such object in the bucket
    FABRICATION_ARTIFACT_STORAGE_UNAVAILABLE    the storage read or sign call failed
    FABRICATION_ARTIFACT_SIGN_FAILED            storage returned no usable URL

WHAT IT DOES NOT DO
===================
No upload, delete, move, copy, bucket creation, policy change, database write or
migration. It never returns the storage path, the bucket name or a credential.
The signed URL is the only way to the bytes, and it expires.

The route that calls this module does the authentication and project
authorisation (`require_reviewer` + `authorize_project`). This module validates
only the recorded row and the derivation.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping

from app.production_fabrication_artifact import (
    FABRICATION_BUCKET,
    FABRICATION_CONTENT_TYPE,
    FABRICATION_OBJECT_NAME,
    VERIFIED_STATUS,
    ArtifactRefused,
    connection_artifact_segment,
    durable_object_path,
)

SCHEMA = "steelspec-fabrication-artifact-access-1"
SIGNED_URL_TTL_SECONDS = 120
MAX_SIGNED_URL_TTL_SECONDS = 300
MIN_SIGNED_URL_TTL_SECONDS = 30

FABRICATION_ARTIFACT_INPUT_REFUSED = "FABRICATION_ARTIFACT_INPUT_REFUSED"
FABRICATION_ARTIFACT_NOT_FOUND = "FABRICATION_ARTIFACT_NOT_FOUND"
FABRICATION_ARTIFACT_AMBIGUOUS = "FABRICATION_ARTIFACT_AMBIGUOUS"
FABRICATION_ARTIFACT_CONNECTION_MISMATCH = "FABRICATION_ARTIFACT_CONNECTION_MISMATCH"
FABRICATION_ARTIFACT_NOT_GENERATED = "FABRICATION_ARTIFACT_NOT_GENERATED"
FABRICATION_ARTIFACT_NOT_VERIFIED = "FABRICATION_ARTIFACT_NOT_VERIFIED"
FABRICATION_ARTIFACT_INSTANCE_INCONSISTENT = "FABRICATION_ARTIFACT_INSTANCE_INCONSISTENT"
FABRICATION_ARTIFACT_IDENTITY_REFUSED = "FABRICATION_ARTIFACT_IDENTITY_REFUSED"
FABRICATION_ARTIFACT_PATH_REFUSED = "FABRICATION_ARTIFACT_PATH_REFUSED"
FABRICATION_ARTIFACT_OBJECT_MISSING = "FABRICATION_ARTIFACT_OBJECT_MISSING"
FABRICATION_ARTIFACT_STORAGE_UNAVAILABLE = "FABRICATION_ARTIFACT_STORAGE_UNAVAILABLE"
FABRICATION_ARTIFACT_SIGN_FAILED = "FABRICATION_ARTIFACT_SIGN_FAILED"

REFUSAL_CODES = (
    FABRICATION_ARTIFACT_INPUT_REFUSED,
    FABRICATION_ARTIFACT_NOT_FOUND,
    FABRICATION_ARTIFACT_AMBIGUOUS,
    FABRICATION_ARTIFACT_CONNECTION_MISMATCH,
    FABRICATION_ARTIFACT_NOT_GENERATED,
    FABRICATION_ARTIFACT_NOT_VERIFIED,
    FABRICATION_ARTIFACT_INSTANCE_INCONSISTENT,
    FABRICATION_ARTIFACT_IDENTITY_REFUSED,
    FABRICATION_ARTIFACT_PATH_REFUSED,
    FABRICATION_ARTIFACT_OBJECT_MISSING,
    FABRICATION_ARTIFACT_STORAGE_UNAVAILABLE,
    FABRICATION_ARTIFACT_SIGN_FAILED,
)


class FabricationArtifactRefused(ValueError):
    """A named refusal. Carries the code and a caller-safe statement."""

    def __init__(self, code: str, statement: str) -> None:
        super().__init__(f"{code}: {statement}")
        self.code = code
        self.statement = statement


@dataclass(frozen=True)
class FabricationArtifactReference:
    """The resolved, server-derived identity of one generated artifact.

    `durable_path` is deliberately NOT part of the wire response. It is held here
    only long enough to ask storage for a signed URL.
    """

    project_id: str
    review_revision: int
    review_package_id: str
    connection_id: str | None
    review_instance_id: str | None
    output_status: str
    verification_status: str
    artifact_segment: str
    durable_path: str
    filename: str = FABRICATION_OBJECT_NAME
    content_type: str = FABRICATION_CONTENT_TYPE


def _text(value: object) -> str | None:
    if isinstance(value, str) and value.strip() and value == value.strip():
        return value
    return None


def _rows(response: object) -> tuple[Mapping[str, Any], ...]:
    data = getattr(response, "data", response)
    if data is None:
        return ()
    if isinstance(data, Mapping):
        return (data,)
    return tuple(row for row in data if isinstance(row, Mapping))


def _error(response: object) -> object | None:
    return getattr(response, "error", None)


def _client(client: Any):
    if client is not None:
        return client
    from app.supabase_client import supabase

    return supabase


def _require_recorded(
    client: Any, table: str, project_id: str, review_revision: int,
) -> Mapping[str, Any]:
    response = client.table(table).select(
        "project_id, review_revision, review_instance_id"
    ).eq("project_id", project_id).eq("review_revision", review_revision).execute()
    if _error(response):
        raise FabricationArtifactRefused(
            FABRICATION_ARTIFACT_STORAGE_UNAVAILABLE,
            "the project's recorded review state could not be read",
        )
    rows = _rows(response)
    if len(rows) != 1:
        raise FabricationArtifactRefused(
            FABRICATION_ARTIFACT_INSTANCE_INCONSISTENT,
            "the project's recorded review revision is missing or ambiguous; "
            "the artifact's review instance cannot be established",
        )
    return rows[0]


def resolve_artifact_reference(
    *,
    project_row: Mapping[str, Any],
    review_revision: object,
    review_package_id: object,
    connection_id: object = None,
    client: Any = None,
) -> FabricationArtifactReference:
    """Resolve ONE generated artifact from a project's recorded review item.

    The caller has already authenticated and authorised the project. This function
    re-reads only that project's row, at the named revision and package, and
    derives the object path from recorded identifiers.
    """
    if not isinstance(review_revision, int) or isinstance(review_revision, bool) \
            or review_revision < 0:
        raise FabricationArtifactRefused(
            FABRICATION_ARTIFACT_INPUT_REFUSED,
            "review_revision must be a non-negative whole number",
        )
    package = _text(review_package_id)
    if package is None:
        raise FabricationArtifactRefused(
            FABRICATION_ARTIFACT_INPUT_REFUSED,
            "review_package_id must be a non-empty string with no surrounding whitespace",
        )
    if connection_id is not None:
        connection_id = _text(connection_id)
        if connection_id is None:
            raise FabricationArtifactRefused(
                FABRICATION_ARTIFACT_INPUT_REFUSED,
                "connection_id, when supplied, must be a non-empty string with no "
                "surrounding whitespace",
            )

    project_id = _text((project_row or {}).get("id"))
    user_id = _text((project_row or {}).get("user_id"))
    if project_id is None or user_id is None:
        raise FabricationArtifactRefused(
            FABRICATION_ARTIFACT_INPUT_REFUSED,
            "the authorised project row does not state its id and owner",
        )

    store = _client(client)
    response = store.table("connection_review_items").select(
        "project_id, review_revision, review_package_id, review_instance_id, "
        "connection_id, output_status, verification_status"
    ).eq("project_id", project_id).eq(
        "review_revision", review_revision
    ).eq("review_package_id", package).execute()
    if _error(response):
        raise FabricationArtifactRefused(
            FABRICATION_ARTIFACT_STORAGE_UNAVAILABLE,
            "the project's recorded review items could not be read",
        )
    rows = _rows(response)
    if len(rows) == 0:
        raise FabricationArtifactRefused(
            FABRICATION_ARTIFACT_NOT_FOUND,
            "no recorded review item exists for this project, revision and package",
        )
    if len(rows) > 1:
        raise FabricationArtifactRefused(
            FABRICATION_ARTIFACT_AMBIGUOUS,
            "more than one recorded review item matches this project, revision and package",
        )
    row = rows[0]

    recorded_connection = _text(row.get("connection_id"))
    if connection_id is not None and connection_id != recorded_connection:
        raise FabricationArtifactRefused(
            FABRICATION_ARTIFACT_CONNECTION_MISMATCH,
            "the named connection is not the connection recorded for this revision and package",
        )

    output_status = row.get("output_status")
    if output_status != "GENERATED":
        raise FabricationArtifactRefused(
            FABRICATION_ARTIFACT_NOT_GENERATED,
            f"the recorded output status is {output_status!r}; only GENERATED has an artifact",
        )
    verification_status = row.get("verification_status")
    if verification_status != VERIFIED_STATUS:
        raise FabricationArtifactRefused(
            FABRICATION_ARTIFACT_NOT_VERIFIED,
            f"the recorded verification status is {verification_status!r}; only "
            f"{VERIFIED_STATUS} is addressable",
        )

    snapshot = _require_recorded(
        store, "connection_review_snapshots", project_id, review_revision)
    item_instance = row.get("review_instance_id")
    snapshot_instance = snapshot.get("review_instance_id")
    if item_instance != snapshot_instance:
        raise FabricationArtifactRefused(
            FABRICATION_ARTIFACT_INSTANCE_INCONSISTENT,
            "the review item and its snapshot disagree about the review instance; "
            "no artifact path is derived from an inconsistent record",
        )
    instance = None if item_instance is None else _text(item_instance)
    if item_instance is not None and instance is None:
        raise FabricationArtifactRefused(
            FABRICATION_ARTIFACT_INSTANCE_INCONSISTENT,
            "the recorded review instance is not a usable identifier",
        )

    try:
        segment = connection_artifact_segment(package, instance, review_revision)
        durable_path = durable_object_path(user_id, project_id, segment)
    except ArtifactRefused as refused:
        raise FabricationArtifactRefused(
            FABRICATION_ARTIFACT_IDENTITY_REFUSED,
            f"the recorded identifiers cannot form a safe artifact path ({refused.code})",
        ) from refused

    prefix = f"{user_id}/{project_id}/"
    if not durable_path.startswith(prefix) \
            or not durable_path.endswith(f"/{FABRICATION_OBJECT_NAME}") \
            or ".." in durable_path.split("/"):
        raise FabricationArtifactRefused(
            FABRICATION_ARTIFACT_PATH_REFUSED,
            "the derived path is not this project's fabrication object",
        )

    return FabricationArtifactReference(
        project_id=project_id,
        review_revision=review_revision,
        review_package_id=package,
        connection_id=recorded_connection,
        review_instance_id=instance,
        output_status="GENERATED",
        verification_status=VERIFIED_STATUS,
        artifact_segment=segment,
        durable_path=durable_path,
    )


def sign_artifact_url(
    reference: FabricationArtifactReference,
    *,
    client: Any = None,
    expires_in: int = SIGNED_URL_TTL_SECONDS,
) -> str:
    """Mint ONE short-lived signed URL for the resolved object.

    The path is the reference's server-derived path. The caller supplies neither
    the bucket nor the path.
    """
    if not isinstance(expires_in, int) or isinstance(expires_in, bool) \
            or not (MIN_SIGNED_URL_TTL_SECONDS <= expires_in
                    <= MAX_SIGNED_URL_TTL_SECONDS):
        raise FabricationArtifactRefused(
            FABRICATION_ARTIFACT_INPUT_REFUSED,
            f"expires_in must be an integer between {MIN_SIGNED_URL_TTL_SECONDS} and "
            f"{MAX_SIGNED_URL_TTL_SECONDS} seconds",
        )
    store = _client(client)
    try:
        bucket = store.storage.from_(FABRICATION_BUCKET)
        if not bucket.exists(reference.durable_path):
            raise FabricationArtifactRefused(
                FABRICATION_ARTIFACT_OBJECT_MISSING,
                "the recorded artifact is not present in the fabrication bucket",
            )
        signed = bucket.create_signed_url(reference.durable_path, expires_in)
    except FabricationArtifactRefused:
        raise
    except Exception as error:
        raise FabricationArtifactRefused(
            FABRICATION_ARTIFACT_STORAGE_UNAVAILABLE,
            "the fabrication storage could not be reached",
        ) from error

    url = None
    if isinstance(signed, Mapping):
        url = signed.get("signedURL") or signed.get("signedUrl")
    if not isinstance(url, str) or not url.startswith(("https://", "http://")):
        raise FabricationArtifactRefused(
            FABRICATION_ARTIFACT_SIGN_FAILED,
            "storage did not return a usable signed URL",
        )
    return url


def access_response(
    reference: FabricationArtifactReference,
    signed_url: str,
    *,
    expires_in: int = SIGNED_URL_TTL_SECONDS,
) -> dict[str, Any]:
    """The wire form. No storage path, bucket name or credential is included."""
    return {
        "schema": SCHEMA,
        "project_id": reference.project_id,
        "review_revision": reference.review_revision,
        "review_package_id": reference.review_package_id,
        "connection_id": reference.connection_id,
        "review_instance_id": reference.review_instance_id,
        "output_status": reference.output_status,
        "verification_status": reference.verification_status,
        "filename": reference.filename,
        "content_type": reference.content_type,
        "expires_in_seconds": expires_in,
        "signed_url": signed_url,
        "reference_basis": "DERIVED_FROM_RECORDED_REVIEW_ITEM",
        "durable_path_recorded": False,
        "engineering_approval": False,
        "fabrication_ready": False,
        "note": (
            "This is a generated fabrication artifact, not engineering approval "
            "and not fabrication release."
        ),
    }


def resolve_and_sign(
    *,
    project_row: Mapping[str, Any],
    review_revision: object,
    review_package_id: object,
    connection_id: object = None,
    client: Any = None,
    expires_in: int = SIGNED_URL_TTL_SECONDS,
) -> dict[str, Any]:
    """Resolve the recorded artifact and return the signed-URL wire response."""
    reference = resolve_artifact_reference(
        project_row=project_row,
        review_revision=review_revision,
        review_package_id=review_package_id,
        connection_id=connection_id,
        client=client,
    )
    signed_url = sign_artifact_url(
        reference, client=client, expires_in=expires_in)
    return access_response(reference, signed_url, expires_in=expires_in)


__all__ = [
    "SCHEMA",
    "SIGNED_URL_TTL_SECONDS",
    "REFUSAL_CODES",
    "FabricationArtifactRefused",
    "FabricationArtifactReference",
    "resolve_artifact_reference",
    "sign_artifact_url",
    "access_response",
    "resolve_and_sign",
    "FABRICATION_ARTIFACT_INPUT_REFUSED",
    "FABRICATION_ARTIFACT_NOT_FOUND",
    "FABRICATION_ARTIFACT_AMBIGUOUS",
    "FABRICATION_ARTIFACT_CONNECTION_MISMATCH",
    "FABRICATION_ARTIFACT_NOT_GENERATED",
    "FABRICATION_ARTIFACT_NOT_VERIFIED",
    "FABRICATION_ARTIFACT_INSTANCE_INCONSISTENT",
    "FABRICATION_ARTIFACT_IDENTITY_REFUSED",
    "FABRICATION_ARTIFACT_PATH_REFUSED",
    "FABRICATION_ARTIFACT_OBJECT_MISSING",
    "FABRICATION_ARTIFACT_STORAGE_UNAVAILABLE",
    "FABRICATION_ARTIFACT_SIGN_FAILED",
]
