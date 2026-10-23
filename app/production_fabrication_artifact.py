"""
J45 — THE FABRICATION ARTIFACT: LOCAL WORKING DIRECTORY AND DURABLE STORAGE.

WHY THIS MODULE EXISTS
----------------------
A connection a human has reviewed eventually has to become a fabricated part,
and the drawing that says how is a PDF produced LOCALLY by the CAD engine,
verified LOCALLY against the reviewed record, and then kept somewhere that
outlives the process that made it. J43 designed that sequence; J44 built the
liveness device that stops two reviewers racing over it. Neither built the
storage half. The sequence they designed is:

    generate -> verify -> UPLOAD -> J22 snapshot -> projects pointer
             -> package composition/upload (M67E) -> release

This module is the UPLOAD step, plus the local directory the generation step
needs before it. It is deliberately the smallest thing that can carry them.

IT HAS NO ROUTE OF ITS OWN
--------------------------
Nothing here registers an HTTP route. Nothing here authenticates a caller,
resolves a connection, records a review, acquires or releases a claim, reads a
project row, generates a drawing or calls a model. It IS reached from HTTP: the
J47 production resolve route calls `upload_verified_artifact`, and the M67E
package composition calls `upload_package_drawing`. It remains a module BESIDE
the review package rather than inside it — see WHY IT IS NOT IN THE REVIEW
PACKAGE below.

THE FOUR THINGS IT OWNS
-----------------------
1. THE WORKING DIRECTORY. One configured location, `ARTIFACT_WORKING_DIR`, with
   no default. A fabricated drawing is a deliverable; writing it into whatever
   directory the process happened to start in, or into a shared /tmp, is how one
   project's drawing ends up beside another's. Unset is a refusal, not a guess.

2. THE WORKSPACE. `<working dir>/<project_id>/<connection_id>/` — derived from
   server-controlled identifiers, never from a path a caller supplies, so the
   two ids that name a connection are also the two ids that isolate its files.
   The resolved workspace is asserted to still be inside the working directory,
   which is the check that makes the segment rule below load-bearing rather
   than decorative.

3. THE DURABLE OBJECT PATH. `<user_id>/<project_id>/<connection_id>/fabrication.pdf`
   — deterministic, so re-running the same connection overwrites its own object
   and never produces a second one, and identical to the namespace the browser
   policies on `storage.objects` already require (`foldername(name)[1]` must
   equal the owner's auth id). There is no timestamp in it, no reviewer in it,
   and no caller-supplied part anywhere in it.

4. THE UPLOAD. One object, one bucket, `application/pdf`. It runs only for an
   artifact whose verification status is `VERIFIED`; anything else is refused
   BEFORE the storage call, so a drawing that failed its own verification is
   never uploaded and can never be pointed at by `projects.fab_drawings_pdf_path`.
   Connection artifacts use `upsert=true` (a re-upload overwrites its own
   deterministic object). M67F package drawings use `upsert=false` under a
   review-instance/package/drawing-scoped key, so a collision is a named refusal,
   never a silent replacement.

WHAT IT REFUSES, AND WHY REFUSING IS THE FEATURE
------------------------------------------------
Every refusal below is a value this module will not derive a path from or write
to storage with. They are named codes rather than bare exceptions so a caller
can tell them apart without parsing a message:

    ARTIFACT_REFUSED_NO_WORKING_DIR          nothing is configured
    ARTIFACT_REFUSED_RELATIVE_WORKING_DIR    configured, but not absolute
    ARTIFACT_REFUSED_UNUSABLE_WORKING_DIR    not a directory, not creatable, not writable
    ARTIFACT_REFUSED_UNSAFE_IDENTIFIER       an id that is not one safe path segment
    ARTIFACT_REFUSED_NOT_VERIFIED            not VERIFIED — may never be uploaded
    ARTIFACT_REFUSED_NOT_A_PDF               content that is not a PDF

THERE IS NO FAILED-ARTIFACT STORAGE. No bucket, no path and no constant in this
module represents a failed drawing, because a failed drawing is not a
deliverable: it is a result the caller reports. A module that could file one
durably would invite a pointer to it.

WHAT A REFUSAL IS NOT
---------------------
These are not authentication. `user_id` is passed in by the caller and this
module asserts only its SHAPE. Establishing that the caller really is that user,
and that they own that project, is J19's, and this module deliberately contains
no copy of it — the same division J44 drew around its claim.

WHY IT IS NOT IN THE REVIEW PACKAGE
-----------------------------------
J19 pinned `app/production_review/` as a package that reaches no model, no
drawing and no network, and a test enforces it by rejecting the very tokens an
upload needs. A storage layer inside that package would break the boundary that
makes the package safe to import. So this module sits beside it, as the other
two production-layer modules do, and the package is left exactly as J19 built it.
"""
from __future__ import annotations

import hashlib
import os
import re
import tempfile
from pathlib import Path
from typing import Any

# --- The durable bucket. It is created private and NO `storage.objects` policy
# --- names it, so it is unreachable by the browser roles: every policy that
# --- exists on that table is scoped by an explicit `bucket_id = '<name>'`
# --- predicate, and a bucket no policy names admits nobody but the service role,
# --- which bypasses row-level security entirely.
FABRICATION_BUCKET = "fabrication-drawings"

# --- The object's name, used for both halves: the generated PDF in the workspace
# --- and the uploaded PDF in the bucket. One name, so the artifact does not
# --- change identity on the way out.
FABRICATION_OBJECT_NAME = "fabrication.pdf"

# --- Explicit, not sniffed. The bucket is created with `application/pdf` as its
# --- only allowed type, so this value is enforced twice: here and by Storage.
FABRICATION_CONTENT_TYPE = "application/pdf"

# --- Per-artifact durability bounds. The materialization deadline is deliberately
# --- shorter than J44's 900 s review-claim lease so a retrieval cannot outlive the
# --- claim that authorised it.
MAX_ARTIFACT_BYTES = 64 * 1024 * 1024
ARTIFACT_DOWNLOAD_READ_TIMEOUT_SECONDS = 60.0
ARTIFACT_DOWNLOAD_DEADLINE_SECONDS = 300.0

ARTIFACT_REFUSED_OBJECT_MISSING = "ARTIFACT_REFUSED_OBJECT_MISSING"
ARTIFACT_REFUSED_OBJECT_TOO_LARGE = "ARTIFACT_REFUSED_OBJECT_TOO_LARGE"
ARTIFACT_REFUSED_SHA_MISMATCH = "ARTIFACT_REFUSED_SHA_MISMATCH"

# --- The environment variable (and `app.config` field) the working directory is
# --- configured by. Read at USE time, never at import: `app.config` does
# --- `os.environ["SUPABASE_URL"]` at import, so importing it here would make this
# --- module unimportable in every environment that has no credentials.
WORKING_DIR_ENV_VAR = "ARTIFACT_WORKING_DIR"

# --- The ONLY verification status that may be uploaded. Written here rather than
# --- imported because its authority (`app/cad_engine/drawing_output_verification.py`)
# --- pulls in pypdf and the whole CAD engine, which this layer must not depend on.
# --- There is still one source of truth: a test pins this constant EQUAL to that
# --- module's VERIFICATION_STATUS_VERIFIED, so the two cannot drift apart silently.
VERIFIED_STATUS = "VERIFIED"

# --- A PDF begins with this. Checked as a prefix, not parsed: parsing a drawing is
# --- the verification layer's job and already has an owner, and this check exists
# --- only to stop non-PDF bytes reaching a bucket that accepts nothing else.
PDF_MAGIC = b"%PDF-"

# --- The most a single path segment may be. Real identifiers here are well inside
# --- it (the project and user ids are UUIDs); the bound exists so an
# --- unbounded string cannot become an unbounded path.
MAX_SEGMENT_LENGTH = 200

ARTIFACT_REFUSED_NO_WORKING_DIR = "ARTIFACT_REFUSED_NO_WORKING_DIR"
ARTIFACT_REFUSED_RELATIVE_WORKING_DIR = "ARTIFACT_REFUSED_RELATIVE_WORKING_DIR"
ARTIFACT_REFUSED_UNUSABLE_WORKING_DIR = "ARTIFACT_REFUSED_UNUSABLE_WORKING_DIR"
ARTIFACT_REFUSED_UNSAFE_IDENTIFIER = "ARTIFACT_REFUSED_UNSAFE_IDENTIFIER"
ARTIFACT_REFUSED_NOT_VERIFIED = "ARTIFACT_REFUSED_NOT_VERIFIED"
ARTIFACT_REFUSED_NOT_A_PDF = "ARTIFACT_REFUSED_NOT_A_PDF"
#: M67F — a non-overwriting upload found an object already at the target key. The existing
#: object was NOT read, replaced or deleted; this request simply did not store its bytes.
ARTIFACT_REFUSED_OBJECT_EXISTS = "ARTIFACT_REFUSED_OBJECT_EXISTS"

# --- The project and the owning user are `uuid NOT NULL` columns on `projects`, so
# --- a canonical lower-case UUID is what a correct caller passes and what an
# --- injected one would have to forge. A UUID cannot contain a separator or a
# --- dot-segment, which is why this rule needs no traversal clause of its own.
_UUID = re.compile(
    r"\A[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\Z"
)

# --- The connection identifier is validated as ONE SAFE SEGMENT rather than as a
# --- UUID, and the difference is deliberate. In this schema the identifier is a
# --- UUID where it is a `uuid` column and `text` where it is not; a rule that
# --- demanded UUID shape would be wrong for the second case, and a rule that
# --- accepted anything but a single safe segment would be wrong for both. So the
# --- rule states exactly what this layer can guarantee: one segment, leading
# --- alphanumeric (which is what excludes "." and ".." for free), and drawn from
# --- an allowlist that contains no separator of either kind.
_SEGMENT = re.compile(
    r"\A[A-Za-z0-9][A-Za-z0-9._:-]{0,%d}\Z" % (MAX_SEGMENT_LENGTH - 1)
)


def is_safe_connection_segment(value: object) -> bool:
    """M67H — the public, side-effect-free form of the segment rule above.

    The review contract, the production request boundary and the drawing
    dispatch all ask the SAME question that `app.cad_engine.connection_identifier`
    states, and a test pins the two patterns EQUAL on a corpus. The rule is
    repeated here rather than imported because J45's boundary requires this
    storage module to import no application module at import time.
    """
    return isinstance(value, str) and bool(_SEGMENT.match(value))


class ArtifactRefused(ValueError):
    """A path or an upload was refused before anything was written.

    Carries the named `code` so a caller can branch on it, and a `statement`
    naming the rule that refused — the same shape J44's `ClaimRefused` uses, so
    the two refusals a fabrication review can meet read alike.
    """

    def __init__(self, code: str, statement: str) -> None:
        super().__init__(f"{code}: {statement}")
        self.code = code
        self.statement = statement


def _describe(value: object) -> str:
    """A short, safe rendering of a rejected value, for a refusal message.

    Truncated and stripped to printable ASCII, so a value carrying a newline or a
    terminal escape cannot rewrite the message it appears in — a refusal is
    logged, and a refusal that can forge log lines is worse than no message.
    """
    if not isinstance(value, str):
        return f"a {type(value).__name__}"
    shown = "".join(char if 32 <= ord(char) < 127 else "?" for char in value[:64])
    return repr(shown) + ("..." if len(value) > 64 else "")


def _owner_id(value: object, name: str) -> str:
    """Return `value` if it is a canonical UUID, else refuse."""
    if not isinstance(value, str) or not _UUID.match(value):
        raise ArtifactRefused(
            ARTIFACT_REFUSED_UNSAFE_IDENTIFIER,
            f"{name} must be a canonical lower-case UUID; got {_describe(value)}",
        )
    return value


def _connection_segment(value: object) -> str:
    """Return `value` if it is one safe path segment, else refuse."""
    if not isinstance(value, str) or not _SEGMENT.match(value):
        raise ArtifactRefused(
            ARTIFACT_REFUSED_UNSAFE_IDENTIFIER,
            f"connection_id must be a single safe path segment "
            f"(no '/', no '\\\\', no '..', at most {MAX_SEGMENT_LENGTH} characters, "
            f"starting with a letter or a digit); got {_describe(value)}",
        )
    return value


def working_directory(working_dir: object = None) -> Path:
    """The configured artifact working directory, created if it does not exist.

    Parameters
    ----------
    working_dir
        Overrides `app.config.ARTIFACT_WORKING_DIR`. Injected by tests; production
        callers pass nothing, and the value is then read from the environment at
        this moment rather than at import.

    Returns
    -------
    pathlib.Path
        An absolute, existing, writable directory.

    Raises
    ------
    ArtifactRefused
        `ARTIFACT_REFUSED_NO_WORKING_DIR` if nothing is configured — there is no
        default and no fallback; `ARTIFACT_REFUSED_RELATIVE_WORKING_DIR` if the
        configured value is not absolute; `ARTIFACT_REFUSED_UNUSABLE_WORKING_DIR`
        if it exists as something other than a directory, cannot be created, or
        cannot be written to.

    Notes
    -----
    The write test is `os.access`, which reports the permission bits rather than
    whether a write would actually land — a read-only filesystem mounted over a
    writable-looking directory is not detected here. It is a check, not a
    guarantee; the write itself remains the proof, and it fails loudly.
    """
    if working_dir is None:
        from app.config import ARTIFACT_WORKING_DIR as working_dir

    if not isinstance(working_dir, (str, os.PathLike)) or (
        isinstance(working_dir, str) and not working_dir.strip()
    ):
        raise ArtifactRefused(
            ARTIFACT_REFUSED_NO_WORKING_DIR,
            f"no artifact working directory is configured: set {WORKING_DIR_ENV_VAR} "
            f"to an absolute path. There is no default, by design.",
        )

    path = Path(working_dir)
    if not path.is_absolute():
        raise ArtifactRefused(
            ARTIFACT_REFUSED_RELATIVE_WORKING_DIR,
            f"the artifact working directory must be absolute; got {_describe(working_dir)}",
        )

    try:
        path.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise ArtifactRefused(
            ARTIFACT_REFUSED_UNUSABLE_WORKING_DIR,
            f"the artifact working directory {str(path)!r} could not be created: {exc}",
        ) from exc

    if not path.is_dir():
        raise ArtifactRefused(
            ARTIFACT_REFUSED_UNUSABLE_WORKING_DIR,
            f"the artifact working directory {str(path)!r} exists and is not a directory",
        )
    if not os.access(path, os.W_OK | os.X_OK):
        raise ArtifactRefused(
            ARTIFACT_REFUSED_UNUSABLE_WORKING_DIR,
            f"the artifact working directory {str(path)!r} is not writable by this process",
        )
    return path


def connection_workspace(
    project_id: object, connection_id: object, *, working_dir: object = None
) -> Path:
    """The directory one connection's artifact is built in. Created if absent.

    The workspace is `<working dir>/<project_id>/<connection_id>/`. Both segments
    come from identifiers the caller holds server-side; neither is a path a
    request body could supply. Two connections in one project therefore cannot
    see each other's files, and the same connection always resolves to the same
    directory.

    Parameters
    ----------
    project_id, connection_id
        Server-controlled identifiers. Validated as one safe path segment each —
        see `_owner_id` and `_connection_segment` for why the two rules differ.
    working_dir
        Injected by tests; see `working_directory`.

    Returns
    -------
    pathlib.Path
        The resolved, existing workspace, asserted to lie inside the working
        directory.

    Raises
    ------
    ArtifactRefused
        Any code `working_directory` raises, or
        `ARTIFACT_REFUSED_UNSAFE_IDENTIFIER` if either identifier is not one safe
        segment, or if the resolved workspace escapes the working directory.
    """
    root = working_directory(working_dir)
    project = _owner_id(project_id, "project_id")
    connection = _connection_segment(connection_id)

    workspace = (root / project / connection).resolve()
    # The segment rules above already make an escape impossible; this asserts the
    # property that actually matters, on the resolved path, so a future change to
    # either rule cannot quietly reintroduce one. `root.resolve()` is recomputed
    # because `root` itself may be reached through a symlink.
    if not workspace.is_relative_to(root.resolve()):
        raise ArtifactRefused(
            ARTIFACT_REFUSED_UNSAFE_IDENTIFIER,
            f"the workspace for project_id={_describe(project_id)} "
            f"connection_id={_describe(connection_id)} resolves outside the "
            f"working directory",
        )

    try:
        workspace.mkdir(parents=True, exist_ok=True)
    except OSError as error:
        # M67H — a filesystem failure is a NAMED refusal, not a raw OSError that
        # escapes to a generic 500. The statement deliberately carries no OS
        # error text or configured path: those can name the server's layout.
        raise ArtifactRefused(
            ARTIFACT_REFUSED_UNUSABLE_WORKING_DIR,
            "the connection workspace could not be created; the artifact working "
            "directory is not writable by this process",
        ) from error
    return workspace


def local_artifact_path(
    project_id: object, connection_id: object, *, working_dir: object = None
) -> Path:
    """Where in the workspace the generated PDF is written and verified.

    A name, not a write: nothing is created here but the workspace directory
    itself. The milestones that generate and verify the drawing read this path
    rather than composing one, so the artifact has exactly one local identity.
    """
    return connection_workspace(project_id, connection_id, working_dir=working_dir) / (
        FABRICATION_OBJECT_NAME
    )


def durable_object_path(user_id: object, project_id: object, connection_id: object) -> str:
    """The object path a verified artifact is stored at, and only that. Pure.

    `<user_id>/<project_id>/<connection_id>/fabrication.pdf`, from identifiers the
    server holds. Deterministic: the same connection always yields the same
    string, which is what makes re-uploading an overwrite of the artifact's own
    object rather than the creation of a second one. It contains no timestamp and
    no reviewer identity.

    `connection_id` may be the review-instance-scoped segment produced by
    `connection_artifact_segment` (M67G): for a real review instance that is
    `package-r<revision>-i<instance>-<package_id>`, so two documents sharing a
    review-package label get distinct durable objects. The legacy project-scoped
    segment remains the bare package id.

    The first segment is the owner's user id, which is not decoration: the
    deployed policies on `storage.objects` require exactly that — each is scoped
    to a bucket and to `foldername(name)[1] = auth.uid()` — so an object stored
    under this shape is one the owning browser session may read, and no other's.

    This function touches neither the filesystem nor the network.
    """
    owner = _owner_id(user_id, "user_id")
    project = _owner_id(project_id, "project_id")
    connection = _connection_segment(connection_id)
    return f"{owner}/{project}/{connection}/{FABRICATION_OBJECT_NAME}"


def single_part_object_name(connection_id: object, mark: object) -> str:
    """The dispatch's own single-part local/durable leaf name, validated as one segment."""
    return f"{_connection_segment(connection_id)}-{_connection_segment(mark)}-part.pdf"


def durable_single_part_object_path(
    user_id: object, project_id: object, artifact_segment: object,
    connection_id: object, mark: object,
) -> str:
    """The deterministic sibling object for one verified single-part sheet.

    It lives in the SAME connection directory as the primary artifact, whose
    terminal name stays `fabrication.pdf`; per-artifact identity is the leaf.
    """
    owner = _owner_id(user_id, "user_id")
    project = _owner_id(project_id, "project_id")
    segment = _connection_segment(artifact_segment)
    return f"{owner}/{project}/{segment}/{single_part_object_name(connection_id, mark)}"


def upload_single_part_artifact(
    *,
    user_id: object,
    project_id: object,
    artifact_segment: object,
    connection_id: object,
    mark: object,
    content: object,
    verification_status: object,
    client: Any = None,
    upsert: bool = False,
) -> str:
    """Upload ONE verified single-part sheet to its deterministic sibling object."""
    if not isinstance(upsert, bool):
        raise TypeError(f"upsert must be a bool (got {_describe(upsert)})")
    owner = _owner_id(user_id, "user_id")
    project = _owner_id(project_id, "project_id")
    segment = _connection_segment(artifact_segment)
    path = f"{owner}/{project}/{segment}/{single_part_object_name(connection_id, mark)}"
    if verification_status != VERIFIED_STATUS:
        raise ArtifactRefused(
            ARTIFACT_REFUSED_NOT_VERIFIED,
            f"only a {VERIFIED_STATUS} artifact may be uploaded; got "
            f"{_describe(verification_status)}",
        )
    if not isinstance(content, (bytes, bytearray)) or not bytes(content).startswith(PDF_MAGIC):
        raise ArtifactRefused(
            ARTIFACT_REFUSED_NOT_A_PDF,
            f"the artifact must be PDF bytes beginning {PDF_MAGIC!r}",
        )
    if client is None:  # pragma: no cover - production path; tests inject a client
        from app.supabase_client import supabase as client
    try:
        client.storage.from_(FABRICATION_BUCKET).upload(
            path,
            bytes(content),
            file_options={
                "content-type": FABRICATION_CONTENT_TYPE,
                "upsert": "true" if upsert else "false",
            },
        )
    except Exception as error:
        if upsert is False and _is_object_exists_error(error):
            raise ArtifactRefused(
                ARTIFACT_REFUSED_OBJECT_EXISTS,
                "a single-part durable identity already exists; the existing object was "
                "not read, replaced or deleted",
            ) from error
        raise
    return path


def _download_object_bytes(
    path: str,
    *,
    client: Any,
    max_bytes: int | None,
    read_timeout: float,
    deadline: float,
) -> bytes:
    """The one download seam. Lazy import keeps this module importable without network."""
    from app.storage_download import download_from_uploads

    return download_from_uploads(
        path, client=client, bucket=FABRICATION_BUCKET, max_bytes=max_bytes,
        read_timeout=read_timeout, deadline=deadline,
    )


def _materialize_pdf(
    *,
    object_path: str,
    expected_sha256: str,
    workspace: Path,
    local_name: str,
    client: Any,
    max_bytes: int,
    read_timeout: float,
    deadline: float,
) -> tuple[Path, str]:
    """Download one durable object, verify it, and write the recorded local basename.

    SHA-256 and PDF magic are checked BEFORE anything is written. The write is atomic
    (`mkstemp` + `os.replace`) inside the server-derived workspace.
    """
    from storage3.exceptions import StorageApiError
    from app.storage_download import StorageDownloadTooLarge

    if not isinstance(expected_sha256, str) or not re.fullmatch(
            r"[0-9a-f]{64}", expected_sha256):
        raise ArtifactRefused(
            ARTIFACT_REFUSED_SHA_MISMATCH,
            "the expected artifact digest is not a lower-case 64-hex SHA-256",
        )
    if not local_name or Path(local_name).name != local_name:
        raise ArtifactRefused(
            ARTIFACT_REFUSED_UNSAFE_IDENTIFIER,
            f"{local_name!r} is not one safe local artifact name",
        )
    workspace = Path(workspace)
    try:
        content = _download_object_bytes(
            object_path, client=client, max_bytes=max_bytes,
            read_timeout=read_timeout, deadline=deadline,
        )
    except StorageDownloadTooLarge:
        raise ArtifactRefused(
            ARTIFACT_REFUSED_OBJECT_TOO_LARGE,
            "the durable artifact exceeds the configured byte cap",
        ) from None
    except StorageApiError as error:
        status = getattr(error, "status", None)
        if status is None:
            status = getattr(error, "statusCode", None)
        code = getattr(error, "code", None)
        if str(status) == "404" or code in ("NotFound", "not_found", "NoSuchKey"):
            raise ArtifactRefused(
                ARTIFACT_REFUSED_OBJECT_MISSING,
                "the recorded durable artifact does not exist",
            ) from None
        raise
    actual = hashlib.sha256(content).hexdigest()
    if actual != expected_sha256:
        raise ArtifactRefused(
            ARTIFACT_REFUSED_SHA_MISMATCH,
            f"the durable artifact digest {actual!r} does not match the recorded "
            f"{expected_sha256!r}; no local file was written",
        )
    if not bytes(content).startswith(PDF_MAGIC):
        raise ArtifactRefused(
            ARTIFACT_REFUSED_NOT_A_PDF,
            "the durable object is not a PDF; no local file was written",
        )
    workspace.mkdir(parents=True, exist_ok=True)
    destination = (workspace / local_name).resolve()
    if not destination.is_relative_to(workspace.resolve()):
        raise ArtifactRefused(
            ARTIFACT_REFUSED_UNSAFE_IDENTIFIER,
            "the materialized artifact would escape the server-derived workspace",
        )
    descriptor, temporary = tempfile.mkstemp(
        prefix=".download-", suffix=".part", dir=workspace)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(bytes(content))
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, destination)
    except BaseException:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise
    return destination, actual


def download_connection_artifact(
    *, user_id: object, project_id: object, artifact_segment: object,
    connection_id: object, expected_sha256: str, working_dir: object = None,
    client: Any = None, max_bytes: int = MAX_ARTIFACT_BYTES,
    read_timeout: float = ARTIFACT_DOWNLOAD_READ_TIMEOUT_SECONDS,
    deadline: float = ARTIFACT_DOWNLOAD_DEADLINE_SECONDS,
) -> tuple[Path, str]:
    """Re-materialize ONE connection artifact under its recorded local basename."""
    workspace = connection_workspace(
        project_id, artifact_segment, working_dir=working_dir)
    object_path = durable_object_path(user_id, project_id, artifact_segment)
    local_name = f"{_connection_segment(connection_id)}-fabrication.pdf"
    return _materialize_pdf(
        object_path=object_path, expected_sha256=expected_sha256,
        workspace=workspace, local_name=local_name, client=client,
        max_bytes=max_bytes, read_timeout=read_timeout, deadline=deadline,
    )


def download_single_part_artifact(
    *, user_id: object, project_id: object, artifact_segment: object,
    connection_id: object, mark: object, expected_sha256: str,
    working_dir: object = None, client: Any = None,
    max_bytes: int = MAX_ARTIFACT_BYTES,
    read_timeout: float = ARTIFACT_DOWNLOAD_READ_TIMEOUT_SECONDS,
    deadline: float = ARTIFACT_DOWNLOAD_DEADLINE_SECONDS,
) -> tuple[Path, str]:
    """Re-materialize ONE single-part sheet under its recorded local basename."""
    workspace = connection_workspace(
        project_id, artifact_segment, working_dir=working_dir)
    object_path = durable_single_part_object_path(
        user_id, project_id, artifact_segment, connection_id, mark)
    local_name = single_part_object_name(connection_id, mark)
    return _materialize_pdf(
        object_path=object_path, expected_sha256=expected_sha256,
        workspace=workspace, local_name=local_name, client=client,
        max_bytes=max_bytes, read_timeout=read_timeout, deadline=deadline,
    )


def upload_verified_artifact(
    *,
    user_id: object,
    project_id: object,
    connection_id: object,
    content: object,
    verification_status: object,
    client: Any = None,
    upsert: bool = True,
    expected_sha256: object = None,
) -> str:
    """Upload ONE verified PDF and return the path it was stored at.

    The bucket and the path are the module's, never the caller's: there is no
    parameter for either, and no caller-supplied string reaches the path.

    Parameters
    ----------
    user_id, project_id, connection_id
        Server-controlled. `user_id` is the project's owner, established by the
        caller's own authorization step — this module asserts its shape and
        nothing else.
    content
        The artifact's bytes. Not a path: this layer never opens a file the caller
        named, so no request body can steer a read.
    verification_status
        Required, and must be exactly `VERIFIED_STATUS`. There is no default, so a
        caller cannot omit it and have a drawing uploaded by omission.
    client
        The application's Supabase client. Defaults to
        `app.supabase_client.supabase`, imported lazily so this module can be
        imported without credentials. The client's own storage session is reused
        — this module creates no second client and holds no credential.
    upsert
        Defaults to True, preserving the connection-artifact path's documented
        overwrite semantics. A caller uploading a DELIVERABLE whose key is meant
        to name exactly one artifact (M67F package drawings) passes False: the
        storage API then refuses an existing object instead of replacing it, and
        this function raises `ARTIFACT_REFUSED_OBJECT_EXISTS`. The pre-existing
        object is never read, deleted or repaired.

    Returns
    -------
    str
        The durable object path. Returned only after the upload call returned.

    Raises
    ------
    ArtifactRefused
        `ARTIFACT_REFUSED_NOT_VERIFIED` if the status is anything but `VERIFIED` —
        raised BEFORE the storage call, so an unverified drawing is never
        uploaded; `ARTIFACT_REFUSED_NOT_A_PDF` if the bytes are not a PDF or are
        not bytes; `ARTIFACT_REFUSED_UNSAFE_IDENTIFIER` for an identifier; or
        `ARTIFACT_REFUSED_OBJECT_EXISTS` when `upsert=False` and an object already
        exists at the key.
    storage3.exceptions.StorageApiError
        The storage API answered a non-2xx that is not an existing-object refusal.
        Propagated unchanged: this module does not retry, does not translate, and
        never returns a path for an upload that did not succeed.

    Notes
    -----
    Success is the upload call returning without raising — the same convention
    `app.export.storage_export.upload_and_record` already uses, and the reason no
    read-back follows: a second call could only fail in new ways while telling us
    what the first call's status code already said.

    Connection artifacts keep `upsert=True`: re-uploading a connection overwrites
    its own object rather than erroring. Package drawings pass `upsert=False` so a
    key collision is a loud refusal, never a silent replacement.
    """
    if not isinstance(upsert, bool):
        raise TypeError(f"upsert must be a bool (got {_describe(upsert)})")
    owner = _owner_id(user_id, "user_id")
    project = _owner_id(project_id, "project_id")
    connection = _connection_segment(connection_id)

    # M8E — when the caller holds the digest the bytes were VERIFIED under, the upload
    # seam proves it is handed those exact bytes. No read-back is needed: the same
    # `content` object is what the storage call stores.
    if expected_sha256 is not None:
        if not isinstance(expected_sha256, str) or len(expected_sha256) != 64 \
                or any(character not in "0123456789abcdef" for character in expected_sha256):
            raise ArtifactRefused(
                ARTIFACT_REFUSED_SHA_MISMATCH,
                "expected_sha256 must be one lower-case 64-character SHA-256 digest; got "
                f"{_describe(expected_sha256)}",
            )
        if not isinstance(content, (bytes, bytearray)):
            raise ArtifactRefused(
                ARTIFACT_REFUSED_NOT_A_PDF,
                f"content must be PDF bytes (got {_describe(content)})",
            )
        actual_sha256 = hashlib.sha256(bytes(content)).hexdigest()
        if actual_sha256 != expected_sha256:
            raise ArtifactRefused(
                ARTIFACT_REFUSED_SHA_MISMATCH,
                f"the bytes hash to {actual_sha256}, but the verified digest is "
                f"{expected_sha256}; nothing was uploaded",
            )

    if verification_status != VERIFIED_STATUS:
        raise ArtifactRefused(
            ARTIFACT_REFUSED_NOT_VERIFIED,
            f"only a {VERIFIED_STATUS} artifact may be uploaded; got "
            f"{_describe(verification_status)}. A drawing that did not verify is "
            f"reported to the caller, never stored.",
        )
    if not isinstance(content, (bytes, bytearray)):
        raise ArtifactRefused(
            ARTIFACT_REFUSED_NOT_A_PDF,
            f"the artifact must be PDF bytes beginning {PDF_MAGIC!r}; got "
            f"{_describe(content)}. This layer uploads bytes, never a path.",
        )
    if not bytes(content).startswith(PDF_MAGIC):
        raise ArtifactRefused(
            ARTIFACT_REFUSED_NOT_A_PDF,
            f"the artifact must begin {PDF_MAGIC!r}; got {len(bytes(content))} bytes "
            f"beginning {_describe(bytes(content)[:8].decode('latin-1'))}",
        )

    path = durable_object_path(owner, project, connection)
    if client is None:  # pragma: no cover - production path; tests inject a client
        from app.supabase_client import supabase as client

    try:
        client.storage.from_(FABRICATION_BUCKET).upload(
            path,
            bytes(content),
            file_options={
                "content-type": FABRICATION_CONTENT_TYPE,
                "upsert": "true" if upsert else "false",
            },
        )
    except Exception as error:
        if upsert is False and _is_object_exists_error(error):
            raise ArtifactRefused(
                ARTIFACT_REFUSED_OBJECT_EXISTS,
                "an object already exists at this deliverable's durable identity; the "
                "existing object was not read, replaced or deleted and this request's "
                "bytes were not stored",
            ) from error
        raise
    return path


def _is_object_exists_error(error: BaseException) -> bool:
    """Whether a storage exception is the API's 'object already exists' refusal.

    Duck-typed on purpose: this module deliberately does not import storage3, and a
    generic RuntimeError/OSError must never be reported as a collision. The storage
    service is allowed to answer with a duplicate code, a 409, or a 400 whose message
    says the resource already exists. If a future API changes that shape, the safety
    property is unchanged — `upsert=false` still refuses the overwrite — only the named
    code becomes PACKAGE_UPLOAD_FAILED instead of PACKAGE_UPLOAD_COLLISION.
    """
    if type(error).__name__ not in ("StorageApiError", "StorageException"):
        return False
    status = getattr(error, "status", None)
    if status is None:
        status = getattr(error, "status_code", None)
    code = str(getattr(error, "code", "") or "").lower().replace("_", "").replace("-", "")
    message = str(error).lower()
    return (
        status == 409
        or code in ("duplicate", "resourcealreadyexists", "alreadyexists")
        or (status == 400 and "already exists" in message)
    )


PACKAGE_SEGMENT_PREFIX = "package"


def package_scope_token(review_instance_id: object) -> str:
    """The durable/local namespace token for a review instance, or `project`.

    A revision is a REVIEW INSTANCE's revision, not a project-wide counter. The token is
    the stable identifier the revision chain itself is keyed by, so two documents of one
    project at the same revision cannot share an object namespace. `None` is the explicit
    project-scoped chain legacy callers use; it is not a silent fallback for an unreadable
    instance id (an empty/invalid value is refused).
    """
    if review_instance_id is None:
        return "project"
    return "i" + _connection_segment(review_instance_id)


def connection_artifact_segment(
    package_id: object,
    review_instance_id: object,
    review_revision: object,
) -> str:
    """The one path segment a per-connection artifact is stored under.

    Project-scoped (legacy) chains — `review_instance_id is None` — keep EXACTLY today's
    segment, so existing objects, pointers and consumers are untouched. A real review
    instance gets a deterministic, instance- and revision-scoped segment that mirrors the
    M67F package grammar:

        package-r<revision>-i<review_instance_id>-<package_id>

    `package_id` is a review-package label derived from submission order and is NOT unique
    across documents; the review instance is the identifier the revision chain itself is
    keyed by. The same segment MUST be passed to the local workspace, the durable upload,
    the pointer writer and the M67F package gate, so they cannot diverge.
    """
    package = _connection_segment(package_id)
    if review_instance_id is None:
        return package
    if not isinstance(review_revision, int) or isinstance(review_revision, bool) \
            or review_revision < 0:
        raise ArtifactRefused(
            ARTIFACT_REFUSED_UNSAFE_IDENTIFIER,
            f"review_revision must be a non-negative whole number for an instance-scoped "
            f"connection artifact; got {_describe(review_revision)}",
        )
    return _connection_segment(
        f"{PACKAGE_SEGMENT_PREFIX}-r{review_revision}-"
        f"{package_scope_token(review_instance_id)}-{package}")


def upload_package_drawing(
    *,
    user_id: object,
    project_id: object,
    review_instance_id: object,
    package_id: object,
    review_revision: object,
    drawing_number: object,
    content: object,
    verification_status: object,
    client: Any = None,
    expected_sha256: object = None,
) -> str:
    """Upload ONE packaged drawing to the EXISTING PDF bucket and return its durable path.

    This is the package counterpart of `upload_verified_artifact`; it adds no bucket and
    no content type of its own. The object namespace is:

        <user_id>/<project_id>/package-r<revision>-<scope>-<package_id>-<drawing_number>/fabrication.pdf

    where `<scope>` is `i<review_instance_id>` or `project`. Revision, review instance,
    connection/package identity and the package's own deterministic drawing number are all
    in the key, so two review instances/documents at the same project/revision/drawing
    number cannot collide. Package uploads use `upsert=False`: a second write to the same
    logical identity is a named `ARTIFACT_REFUSED_OBJECT_EXISTS` refusal, never a silent
    replacement.

    `verification_status` is REQUIRED and is the artifact's own recorded status. The
    precondition is real: a non-VERIFIED drawing is refused before the storage call.
    `drawing_number` must contain no leading or trailing whitespace — the value is refused,
    never silently stripped. Identifiers are validated as one safe path segment each.
    """
    if not isinstance(review_revision, int) or isinstance(review_revision, bool) \
            or review_revision < 0:
        raise ArtifactRefused(
            ARTIFACT_REFUSED_UNSAFE_IDENTIFIER,
            f"review_revision must be a non-negative whole number; got "
            f"{_describe(review_revision)}",
        )
    if not isinstance(drawing_number, str) or not drawing_number:
        raise ArtifactRefused(
            ARTIFACT_REFUSED_UNSAFE_IDENTIFIER,
            "drawing_number must be a non-empty string naming the package drawing; got "
            f"{_describe(drawing_number)}",
        )
    if drawing_number != drawing_number.strip():
        raise ArtifactRefused(
            ARTIFACT_REFUSED_UNSAFE_IDENTIFIER,
            "drawing_number must not carry leading or trailing whitespace; it is refused, "
            "never silently normalized, because the identifier would otherwise name a "
            "different logical drawing",
        )
    scope = package_scope_token(review_instance_id)
    package = _connection_segment(package_id)
    segment = _connection_segment(
        f"{PACKAGE_SEGMENT_PREFIX}-r{review_revision}-{scope}-{package}-{drawing_number}")
    return upload_verified_artifact(
        user_id=user_id,
        project_id=project_id,
        connection_id=segment,
        content=content,
        verification_status=verification_status,
        client=client,
        upsert=False,
        expected_sha256=expected_sha256,
    )


__all__ = [
    "ARTIFACT_REFUSED_NOT_A_PDF",
    "ARTIFACT_REFUSED_NOT_VERIFIED",
    "ARTIFACT_REFUSED_NO_WORKING_DIR",
    "ARTIFACT_REFUSED_OBJECT_EXISTS",
    "ARTIFACT_REFUSED_RELATIVE_WORKING_DIR",
    "ARTIFACT_REFUSED_UNSAFE_IDENTIFIER",
    "ARTIFACT_REFUSED_UNUSABLE_WORKING_DIR",
    "ArtifactRefused",
    "FABRICATION_BUCKET",
    "FABRICATION_CONTENT_TYPE",
    "FABRICATION_OBJECT_NAME",
    "MAX_SEGMENT_LENGTH",
    "PACKAGE_SEGMENT_PREFIX",
    "PDF_MAGIC",
    "VERIFIED_STATUS",
    "WORKING_DIR_ENV_VAR",
    "connection_artifact_segment",
    "connection_workspace",
    "durable_object_path",
    "is_safe_connection_segment",
    "local_artifact_path",
    "package_scope_token",
    "upload_package_drawing",
    "upload_verified_artifact",
    "working_directory",
]
