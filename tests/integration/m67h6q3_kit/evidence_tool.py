#!/usr/bin/env python3
"""M67H6Q3 canonical evidence and configuration tool.

Offline only: this module never opens a database connection and imports only the
Python standard library.

FORMAT m67h6q3-baseline/1
  document bytes : canonical JSON + exactly one LF (0x0a)
  sidecar        : "<sha256 of the exact document bytes>\\n" at "<document>.sha256"
  stable_sha256  : sha256(canonical JSON of document["stable"]), no trailing newline

The digest is UNKEYED. It detects accidental change; it is not a signature.
"""

import argparse
import hashlib
import hmac
import json
import os
import re
import stat
import subprocess
import sys

FORMAT = "m67h6q3-baseline/1"
KIT = "M67H6Q3"
ROW_DIGEST_VERSION = "row-to-json-md5-v1"
SI_STATUS = "captured_in_probe"
HEX12 = re.compile(r"[0-9a-f]{12}\Z")
HEX64 = re.compile(r"[0-9a-f]{64}\Z")
MAX_READ = 4 << 20

PROBE_KEYS = {
    "kit", "captured_at_utc", "database", "database_oid", "serialization", "ssl",
    "relations", "columns", "constraints", "indexes", "triggers", "functions",
    "table_privileges", "function_privileges", "row_schema", "rows",
    "sessions", "locks", "prepared_xacts", "replication_slots",
    "system_identifier", "system_identifier_status",
}
DB_KEYS = {
    "name", "user", "session_user", "server_version_num", "server_encoding",
    "datcollate", "datctype", "in_recovery", "transaction_read_only",
    "default_transaction_read_only", "role", "application_name",
}
SER_KEYS = {
    "timezone", "datestyle", "intervalstyle", "bytea_output",
    "extra_float_digits", "client_encoding",
}
SSL_KEYS = {"in_use", "version", "cipher", "bits"}
ROW_ENTRY_KEYS = {"table_name", "n", "digest"}
TARGET_KEYS = {"kind", "host_sha256", "user_sha256", "ref_sha256", "ca_sha256"}
IDENTITY_KEYS = {"database", "database_oid", "system_identifier"}
IDENTITY_DB_KEYS = {"name", "user", "session_user"}
DOC_KEYS = {"format", "kit", "captured_at_utc", "identity", "stable",
            "observation", "stable_sha256"}
STABLE_KEYS = {"serialization", "database", "database_oid", "ssl", "target",
               "relations", "columns", "constraints", "indexes", "triggers",
               "functions", "table_privileges", "function_privileges", "rows"}
STABLE_DB_KEYS = {"server_version_num", "server_encoding", "datcollate",
                  "datctype", "in_recovery", "transaction_read_only",
                  "default_transaction_read_only", "role"}
ROWS_KEYS = {"digest_version", "tables"}
OBSERVATION_KEYS = {"sessions", "locks", "prepared_xacts", "replication_slots",
                    "application_name", "system_identifier_status",
                    "kit_manifest_sha256", "probe_sql_sha256"}

SERVICE_ALLOWED = {"host", "port", "dbname", "user", "sslmode", "sslrootcert"}
SERVICE_FORBIDDEN = {"password", "passfile", "hostaddr", "service", "options",
                     "application_name", "connect_timeout", "channel_binding"}
SERVICE_REQUIRED = ("host", "port", "dbname", "user", "sslmode")
PLACEHOLDERS = ("replace_with", "your_", "changeme", "todo")


class Refusal(Exception):
    def __init__(self, code, detail=""):
        super().__init__(code)
        self.code = code
        self.detail = detail


def refuse(code, detail=""):
    raise Refusal(code, detail)


def canonical_bytes(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=True, allow_nan=False).encode("ascii")


def sha256_hex(data):
    return hashlib.sha256(data).hexdigest()


def canonicalize(value, path="$"):
    """Reject non-JSON values and every float; return a plain JSON tree."""
    if value is None or isinstance(value, (bool, str)):
        return value
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        refuse("FLOAT_NOT_ALLOWED", path)
    if isinstance(value, list):
        return [canonicalize(item, "%s[%d]" % (path, i)) for i, item in enumerate(value)]
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            if not isinstance(key, str):
                refuse("NON_STRING_KEY", path)
            out[key] = canonicalize(item, path + "." + key)
        return out
    refuse("NON_JSON_TYPE", path)


def _no_duplicates(pairs):
    out = {}
    for key, value in pairs:
        if key in out:
            refuse("DUPLICATE_KEY", key)
        out[key] = value
    return out


def _reject_constant(text):
    refuse("NON_FINITE_NUMBER", text)


def parse_json(raw, label):
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        refuse(label + "_NOT_UTF8")
    try:
        return json.loads(text, object_pairs_hook=_no_duplicates,
                          parse_constant=_reject_constant)
    except Refusal:
        raise
    except ValueError as exc:
        refuse(label + "_NOT_JSON", type(exc).__name__)


def require_keys(obj, expected, label):
    if not isinstance(obj, dict):
        refuse(label + "_NOT_OBJECT")
    if set(obj) != expected:
        refuse(label + "_SCHEMA",
               "missing=%s extra=%s" % (sorted(expected - set(obj)),
                                         sorted(set(obj) - expected)))


def read_regular(path, label, modes):
    """Open O_NOFOLLOW, verify the same fd that is read, return (bytes, mode)."""
    flags = os.O_RDONLY | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NOFOLLOW", 0)
    try:
        fd = os.open(path, flags)
    except OSError:
        try:
            if stat.S_ISLNK(os.lstat(path).st_mode):
                refuse(label + "_SYMLINK")
        except OSError:
            pass
        refuse(label + "_OPEN")
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            refuse(label + "_NOT_REGULAR")
        if st.st_uid != os.geteuid():
            refuse(label + "_OWNER")
        if st.st_nlink != 1:
            refuse(label + "_LINK_COUNT")
        if st.st_mode & 0o022:
            refuse(label + "_WRITABLE")
        if modes is not None and stat.S_IMODE(st.st_mode) not in modes:
            refuse(label + "_MODE")
        if st.st_size > MAX_READ:
            refuse(label + "_TOO_LARGE")
        parts, total = [], 0
        while True:
            chunk = os.read(fd, 65536)
            if not chunk:
                break
            total += len(chunk)
            if total > MAX_READ:
                refuse(label + "_TOO_LARGE")
            parts.append(chunk)
        return b"".join(parts), stat.S_IMODE(st.st_mode)
    finally:
        os.close(fd)


def check_parent(path, label):
    parent = os.path.dirname(os.path.abspath(path)) or "."
    try:
        st = os.lstat(parent)
    except OSError:
        refuse(label + "_PARENT_ABSENT")
    if stat.S_ISLNK(st.st_mode):
        refuse(label + "_PARENT_SYMLINK")
    if not stat.S_ISDIR(st.st_mode):
        refuse(label + "_PARENT_NOT_DIR")
    if st.st_uid != os.geteuid():
        refuse(label + "_PARENT_OWNER")
    if (st.st_mode & 0o022) and not (st.st_mode & stat.S_ISVTX):
        refuse(label + "_PARENT_WRITABLE")


def check_acl(path, label):
    if sys.platform != "darwin":
        return
    try:
        result = subprocess.run(["/bin/ls", "-lde", "--", path],
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                text=True)
    except OSError:
        refuse(label + "_ACL_UNDETERMINABLE")
    if result.returncode != 0 or not result.stdout.strip():
        refuse(label + "_ACL_UNDETERMINABLE")
    first = result.stdout.splitlines()[0].split()
    if not first:
        refuse(label + "_ACL_UNDETERMINABLE")
    if "+" in first[0]:
        refuse(label + "_ACL")


def decode_text(raw, label):
    if raw.startswith(b"\xef\xbb\xbf"):
        refuse(label + "_BOM")
    if b"\r" in raw:
        refuse(label + "_CRLF")
    if b"\x00" in raw:
        refuse(label + "_NUL")
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        refuse(label + "_NOT_UTF8")


def _parse_value(rest):
    if not rest:
        return ""
    if rest[0] == "'":
        out, i = [], 1
        while i < len(rest):
            ch = rest[i]
            if ch == "\\":
                i += 1
                if i >= len(rest):
                    refuse("SERVICE_QUOTE_ESCAPE")
                out.append(rest[i])
                i += 1
                continue
            if ch == "'":
                if rest[i + 1:].strip():
                    refuse("SERVICE_VALUE_TRAILING")
                return "".join(out)
            out.append(ch)
            i += 1
        refuse("SERVICE_UNTERMINATED_QUOTE")
    cut = len(rest)
    for index, ch in enumerate(rest):
        if ch.isspace():
            cut = index
            break
    value = rest[:cut]
    if rest[cut:].strip():
        refuse("SERVICE_VALUE_TRAILING")
    if "'" in value or "#" in value:
        refuse("SERVICE_VALUE_CHARACTER")
    return value


def parse_service(text):
    """Strict libpq service format: sections, key=value, no DEFAULT, no ':' key."""
    sections, current = {}, None
    for line in text.split("\n"):
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if stripped.startswith("["):
            end = stripped.find("]")
            if end < 0:
                refuse("SERVICE_SECTION_SYNTAX")
            name = stripped[1:end]
            if stripped[end + 1:].strip():
                refuse("SERVICE_SECTION_TRAILING")
            if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]*", name):
                refuse("SERVICE_SECTION_SYNTAX")
            if name.upper() == "DEFAULT":
                refuse("SERVICE_DEFAULT_SECTION")
            if name in sections:
                refuse("SERVICE_DUPLICATE_SECTION")
            sections[name] = {}
            current = name
            continue
        eq = stripped.find("=")
        if eq < 0:
            refuse("SERVICE_SYNTAX")
        key = stripped[:eq].strip()
        if not re.fullmatch(r"[a-z][a-z0-9_]*", key):
            refuse("SERVICE_KEY_SYNTAX")
        if current is None:
            refuse("SERVICE_KEY_OUTSIDE_SECTION")
        if key in sections[current]:
            refuse("SERVICE_DUPLICATE_KEY")
        sections[current][key] = _parse_value(stripped[eq + 1:].strip())
    return sections


def select_service(sections, name):
    if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]*", name or ""):
        refuse("SERVICE_NAME_INVALID")
    if name.upper() == "DEFAULT":
        refuse("SERVICE_NAME_INVALID")
    if name not in sections:
        refuse("SERVICE_ABSENT")
    service = sections[name]
    keys = set(service)
    if keys & SERVICE_FORBIDDEN:
        refuse("SERVICE_FORBIDDEN_KEY")
    if keys - SERVICE_ALLOWED:
        refuse("SERVICE_UNKNOWN_KEY")
    for key in SERVICE_REQUIRED:
        if not service.get(key):
            refuse("SERVICE_MISSING_KEY")
    if service["sslmode"] != "verify-full":
        refuse("SERVICE_SSLMODE")
    if service["dbname"] != "postgres":
        refuse("SERVICE_DBNAME")
    if service["port"] != "5432":
        refuse("SERVICE_PORT")
    return service


def load_service(path, name):
    raw, _ = read_regular(path, "SERVICE", {0o600, 0o400})
    check_parent(path, "SERVICE")
    check_acl(path, "SERVICE")
    return select_service(parse_service(decode_text(raw, "SERVICE")), name)


def split_passfile_line(line):
    fields, cur, i = [], [], 0
    while i < len(line):
        ch = line[i]
        if ch == "\\":
            i += 1
            if i >= len(line):
                refuse("PASSFILE_TRAILING_BACKSLASH")
            cur.append(line[i])
        elif ch == ":":
            fields.append("".join(cur))
            cur = []
        else:
            cur.append(ch)
        i += 1
    fields.append("".join(cur))
    if len(fields) != 5:
        refuse("PASSFILE_FIELD_COUNT")
    return fields


def load_passfile(path):
    raw, _ = read_regular(path, "PASSFILE", {0o600, 0o400})
    check_parent(path, "PASSFILE")
    check_acl(path, "PASSFILE")
    text = decode_text(raw, "PASSFILE")
    if not text.endswith("\n"):
        refuse("PASSFILE_NO_FINAL_NEWLINE")
    data = []
    for line in text.split("\n")[:-1]:
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if line != line.rstrip():
            refuse("PASSFILE_TRAILING_WHITESPACE")
        data.append(line)
    if len(data) != 1:
        refuse("PASSFILE_DATA_LINE_COUNT")
    return split_passfile_line(data[0])


def check_passfile(fields, service):
    host, port, dbname, user, password = fields
    if "*" in (host, port, dbname, user):
        refuse("PASSFILE_WILDCARD")
    if (host, port, dbname, user) != (service["host"], service["port"],
                                      service["dbname"], service["user"]):
        refuse("PASSFILE_SERVICE_MISMATCH")
    if not password:
        refuse("PASSFILE_EMPTY_PASSWORD")
    if any(marker in password.lower() for marker in PLACEHOLDERS):
        refuse("PASSFILE_PLACEHOLDER")


def check_ca(service, expected_ca_sha256):
    root = service.get("sslrootcert", "")
    if not root:
        refuse("BAD_SSLROOTCERT")
    if not root.startswith("/"):
        refuse("BAD_SSLROOTCERT_PATH")
    try:
        raw, _ = read_regular(root, "SSLROOTCERT", None)
    except Refusal as exc:
        raise exc
    if not raw:
        refuse("SSLROOTCERT_EMPTY")
    check_parent(root, "SSLROOTCERT")
    check_acl(root, "SSLROOTCERT")
    digest = sha256_hex(raw)
    if expected_ca_sha256:
        if not HEX64.fullmatch(expected_ca_sha256):
            refuse("EXPECTED_CA_SHA256_MALFORMED")
        if not hmac.compare_digest(digest, expected_ca_sha256):
            refuse("SSLROOTCERT_DIGEST_MISMATCH")
    return digest


def check_target(service, expected_fp, expected_ca_sha256):
    if not HEX12.fullmatch(expected_fp or ""):
        refuse("EXPECTED_REF_FP_MALFORMED")
    ca_sha256 = check_ca(service, expected_ca_sha256)
    host, user = service["host"], service["user"]
    match = re.fullmatch(r"db\.([a-z0-9]{20})\.supabase\.co", host)
    if match:
        kind = "direct"
        if user != "postgres":
            refuse("BAD_DIRECT_USER")
        ref = match.group(1)
    else:
        if not re.fullmatch(r"aws-[a-z0-9-]+\.pooler\.supabase\.com", host):
            refuse("BAD_HOST")
        kind = "pooler"
        user_match = re.fullmatch(r"postgres\.([a-z0-9]{20})", user)
        if not user_match:
            refuse("BAD_POOLER_USER")
        ref = user_match.group(1)
    if hashlib.sha256(ref.encode()).hexdigest()[:12] != expected_fp:
        refuse("WRONG_PROJECT_REF")
    return {
        "kind": kind,
        "host_sha256": hashlib.sha256(host.encode()).hexdigest(),
        "user_sha256": hashlib.sha256(user.encode()).hexdigest(),
        "ref_sha256": hashlib.sha256(ref.encode()).hexdigest(),
        "ca_sha256": ca_sha256,
    }


def assert_probe_identity(probe, expected_db, expected_role, expected_system_id):
    db = probe.get("database")
    if not isinstance(db, dict):
        refuse("PROBE_SCHEMA", "database")
    missing = DB_KEYS - set(db)
    if missing:
        refuse("PROBE_SCHEMA", "database missing " + ",".join(sorted(missing)))
    if db["name"] != expected_db:
        refuse("IDENTITY_DB_MISMATCH", "%r" % (db["name"],))
    if db["user"] != expected_role:
        refuse("IDENTITY_ROLE_MISMATCH", "%r" % (db["user"],))
    if db["session_user"] != expected_role:
        refuse("IDENTITY_SESSION_ROLE_MISMATCH", "%r" % (db["session_user"],))
    if db["role"] != "none":
        refuse("IDENTITY_ROLE_SET", "%r" % (db["role"],))
    if db["in_recovery"] is not False:
        refuse("IDENTITY_IN_RECOVERY", "%r" % (db["in_recovery"],))
    if db["transaction_read_only"] != "on":
        refuse("IDENTITY_NOT_READ_ONLY", "%r" % (db["transaction_read_only"],))
    if db["default_transaction_read_only"] != "on":
        refuse("IDENTITY_DEFAULT_NOT_READ_ONLY",
               "%r" % (db["default_transaction_read_only"],))
    if type(probe.get("database_oid")) is not int or probe["database_oid"] <= 0:
        refuse("IDENTITY_DATABASE_OID")
    system_identifier = probe.get("system_identifier")
    if not isinstance(system_identifier, str) or not system_identifier.isdigit():
        refuse("IDENTITY_SYSTEM_IDENTIFIER_UNAVAILABLE")
    if expected_system_id and system_identifier != expected_system_id:
        refuse("IDENTITY_SYSTEM_IDENTIFIER_MISMATCH")
    ssl = probe.get("ssl")
    if not isinstance(ssl, dict):
        refuse("PROBE_SCHEMA", "ssl")
    if set(ssl) != SSL_KEYS:
        refuse("PROBE_SCHEMA", "ssl keys")
    if ssl["in_use"] is not True:
        refuse("IDENTITY_TLS_NOT_IN_USE")
    if ssl["version"] not in ("TLSv1.2", "TLSv1.3"):
        refuse("IDENTITY_TLS_VERSION", "%r" % (ssl["version"],))


def build_document(probe_raw, target_raw, manifest_sha, probe_sql_sha,
                   expected_db, expected_role, expected_system_id):
    probe = parse_json(probe_raw, "PROBE")
    require_keys(probe, PROBE_KEYS, "PROBE")
    if probe["kit"] != KIT:
        refuse("PROBE_KIT_MISMATCH", "%r" % (probe["kit"],))
    if not HEX64.fullmatch(manifest_sha or ""):
        refuse("MANIFEST_SHA_MALFORMED")
    if not HEX64.fullmatch(probe_sql_sha or ""):
        refuse("PROBE_SQL_SHA_MALFORMED")
    assert_probe_identity(probe, expected_db, expected_role, expected_system_id)
    if probe["system_identifier_status"] != SI_STATUS:
        refuse("PROBE_SCHEMA", "system_identifier_status")
    if not isinstance(probe["captured_at_utc"], str):
        refuse("PROBE_SCHEMA", "captured_at_utc")

    serialization = probe["serialization"]
    require_keys(serialization, SER_KEYS, "SERIALIZATION")
    if serialization["client_encoding"] != "UTF8":
        refuse("SERIALIZATION_CLIENT_ENCODING")

    db = probe["database"]
    ssl = probe["ssl"]
    target = parse_json(target_raw, "TARGET")
    require_keys(target, TARGET_KEYS, "TARGET")
    if target["kind"] not in ("direct", "pooler"):
        refuse("TARGET_KIND")
    for key in ("host_sha256", "user_sha256", "ref_sha256", "ca_sha256"):
        if not isinstance(target[key], str) or not HEX64.fullmatch(target[key]):
            refuse("TARGET_SHA256", key)

    row_schema = probe["row_schema"]
    if (not isinstance(row_schema, dict)
            or not all(isinstance(value, str) and value for value in row_schema.values())):
        refuse("PROBE_SCHEMA", "row_schema")
    if not isinstance(probe["rows"], list):
        refuse("PROBE_SCHEMA", "rows")
    tables, names = [], []
    for entry in probe["rows"]:
        require_keys(entry, ROW_ENTRY_KEYS, "PROBE_ROW_ENTRY")
        name = entry["table_name"]
        if name not in row_schema:
            refuse("ROW_SCHEMA_MISSING", str(name))
        if type(entry["n"]) is not int:
            refuse("PROBE_SCHEMA", "row count")
        names.append(name)
        tables.append({"table_name": name, "n": entry["n"],
                       "digest": entry["digest"],
                       "schema_signature": row_schema[name]})
    if sorted(names) != sorted(row_schema):
        refuse("ROW_SCHEMA_EXTRA", str(sorted(set(row_schema) - set(names))))

    stable = canonicalize({
        "serialization": serialization,
        "database": {key: db[key] for key in sorted(STABLE_DB_KEYS)},
        "database_oid": probe["database_oid"],
        "ssl": ssl,
        "target": target,
        "relations": probe["relations"],
        "columns": probe["columns"],
        "constraints": probe["constraints"],
        "indexes": probe["indexes"],
        "triggers": probe["triggers"],
        "functions": probe["functions"],
        "table_privileges": probe["table_privileges"],
        "function_privileges": probe["function_privileges"],
        "rows": {"digest_version": ROW_DIGEST_VERSION, "tables": tables},
    })
    identity = canonicalize({
        "database": {key: db[key] for key in sorted(IDENTITY_DB_KEYS)},
        "database_oid": probe["database_oid"],
        "system_identifier": probe["system_identifier"],
    })
    observation = canonicalize({
        "sessions": probe["sessions"],
        "locks": probe["locks"],
        "prepared_xacts": probe["prepared_xacts"],
        "replication_slots": probe["replication_slots"],
        "application_name": db["application_name"],
        "system_identifier_status": probe["system_identifier_status"],
        "kit_manifest_sha256": manifest_sha,
        "probe_sql_sha256": probe_sql_sha,
    })
    document = canonicalize({
        "format": FORMAT,
        "kit": KIT,
        "captured_at_utc": probe["captured_at_utc"],
        "identity": identity,
        "stable": stable,
        "observation": observation,
        "stable_sha256": sha256_hex(canonical_bytes(stable)),
    })
    return document


def _atomic_write(path, data, mode):
    tmp = "%s.tmp.%d" % (path, os.getpid())
    try:
        with open(tmp, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            try:
                os.unlink(tmp)
            except OSError:
                pass


def write_document(document, path):
    data = canonical_bytes(document) + b"\n"
    _atomic_write(path, data, 0o600)
    _atomic_write(path + ".sha256", (sha256_hex(data) + "\n").encode("ascii"), 0o600)
    return sha256_hex(data)


def validate_shape(document):
    require_keys(document, DOC_KEYS, "DOCUMENT")
    if document["format"] != FORMAT:
        refuse("FORMAT_UNSUPPORTED", "%r" % (document["format"],))
    if document["kit"] != KIT:
        refuse("KIT_MISMATCH", "%r" % (document["kit"],))
    if not isinstance(document["captured_at_utc"], str):
        refuse("DOCUMENT_SCHEMA", "captured_at_utc")
    identity = document["identity"]
    require_keys(identity, IDENTITY_KEYS, "IDENTITY")
    require_keys(identity["database"], IDENTITY_DB_KEYS, "IDENTITY_DATABASE")
    if type(identity["database_oid"]) is not int:
        refuse("DOCUMENT_SCHEMA", "database_oid")
    if not isinstance(identity["system_identifier"], str) or not identity["system_identifier"].isdigit():
        refuse("DOCUMENT_SYSTEM_IDENTIFIER")
    stable = document["stable"]
    require_keys(stable, STABLE_KEYS, "STABLE")
    require_keys(stable["database"], STABLE_DB_KEYS, "STABLE_DATABASE")
    require_keys(stable["serialization"], SER_KEYS, "STABLE_SERIALIZATION")
    require_keys(stable["ssl"], SSL_KEYS, "STABLE_SSL")
    require_keys(stable["target"], TARGET_KEYS, "STABLE_TARGET")
    rows = stable["rows"]
    require_keys(rows, ROWS_KEYS, "ROWS")
    if rows["digest_version"] != ROW_DIGEST_VERSION:
        refuse("ROW_DIGEST_VERSION_UNSUPPORTED", "%r" % (rows["digest_version"],))
    if not isinstance(rows["tables"], list):
        refuse("DOCUMENT_SCHEMA", "rows.tables")
    for entry in rows["tables"]:
        require_keys(entry, ROW_ENTRY_KEYS | {"schema_signature"}, "ROW_ENTRY")
        if (not isinstance(entry["table_name"], str) or type(entry["n"]) is not int
                or not isinstance(entry["digest"], str)
                or not isinstance(entry["schema_signature"], str)):
            refuse("DOCUMENT_SCHEMA", "row entry types")
    require_keys(document["observation"], OBSERVATION_KEYS, "OBSERVATION")
    if not isinstance(document["stable_sha256"], str) or not HEX64.fullmatch(document["stable_sha256"]):
        refuse("STABLE_DIGEST_MALFORMED")


def validate_document(path, expected_file_sha256=""):
    raw = _read_document(path, "DOCUMENT")
    side_raw = _read_document(path + ".sha256", "SIDECAR")
    if not re.fullmatch(rb"[0-9a-f]{64}\n", side_raw):
        refuse("SIDECAR_MALFORMED", os.path.basename(path) + ".sha256")
    claimed = side_raw[:-1].decode("ascii")
    actual = sha256_hex(raw)
    if not hmac.compare_digest(claimed, actual):
        refuse("SIDECAR_MISMATCH", "sidecar=%s file=%s" % (claimed, actual))
    if expected_file_sha256:
        if not HEX64.fullmatch(expected_file_sha256):
            refuse("EXPECTED_FILE_SHA256_MALFORMED")
        if not hmac.compare_digest(claimed, expected_file_sha256):
            refuse("BASELINE_ANCHOR_MISMATCH",
                   "recorded=%s file=%s" % (expected_file_sha256, claimed))
    if raw.startswith(b"\xef\xbb\xbf"):
        refuse("DOCUMENT_BOM")
    if b"\r" in raw:
        refuse("DOCUMENT_CR")
    if not raw.endswith(b"\n"):
        refuse("DOCUMENT_NO_FINAL_NEWLINE")
    if raw.endswith(b"\n\n"):
        refuse("DOCUMENT_EXTRA_FINAL_NEWLINE")
    try:
        raw.decode("ascii")
    except UnicodeDecodeError:
        refuse("DOCUMENT_NOT_ASCII")
    document = parse_json(raw, "DOCUMENT")
    if canonical_bytes(document) + b"\n" != raw:
        refuse("DOCUMENT_NOT_CANONICAL")
    validate_shape(document)
    recomputed = sha256_hex(canonical_bytes(document["stable"]))
    if not hmac.compare_digest(document["stable_sha256"], recomputed):
        refuse("STABLE_DIGEST_MISMATCH",
               "embedded=%s recomputed=%s" % (document["stable_sha256"], recomputed))
    return document, actual


def _read_document(path, label="DOCUMENT"):
    try:
        info = os.lstat(path)
    except FileNotFoundError:
        refuse(label + "_MISSING", os.path.basename(path))
    except OSError:
        refuse(label + "_UNREADABLE", os.path.basename(path))
    if stat.S_ISLNK(info.st_mode):
        refuse(label + "_SYMLINK", os.path.basename(path))
    if not stat.S_ISREG(info.st_mode):
        refuse(label + "_NOT_REGULAR", os.path.basename(path))
    if info.st_size > MAX_READ:
        refuse(label + "_TOO_LARGE", os.path.basename(path))
    try:
        with open(path, "rb") as handle:
            return handle.read()
    except OSError:
        refuse(label + "_UNREADABLE", os.path.basename(path))


def report_stable_diff(base, current):
    for key in sorted(STABLE_KEYS - {"rows"}):
        if base[key] != current[key]:
            print("STABLE_SECTION_CHANGED: %s" % key)
    base_rows, current_rows = base["rows"], current["rows"]
    if base_rows["digest_version"] != current_rows["digest_version"]:
        print("ROW_DIGEST_VERSION_CHANGED")
        return
    base_tables = {entry["table_name"]: entry for entry in base_rows["tables"]}
    current_tables = {entry["table_name"]: entry for entry in current_rows["tables"]}
    for name in sorted(set(base_tables) | set(current_tables)):
        old, new = base_tables.get(name), current_tables.get(name)
        if old is None or new is None:
            print("ROW_TABLE_ADDED_OR_REMOVED: %s" % name)
            continue
        if old["schema_signature"] != new["schema_signature"]:
            print("ROW_DIGEST_SCHEMA_CHANGED: table=%s" % name)
            continue
        if old["n"] != new["n"]:
            print("ROW_COUNT_CHANGED: table=%s baseline=%d current=%d"
                  % (name, old["n"], new["n"]))
        if old["digest"] != new["digest"]:
            print("ROW_CONTENT_CHANGED: table=%s" % name)


def verify_documents(baseline_path, current_path, expected_stable_sha256=""):
    base, base_file_sha = validate_document(baseline_path)
    current, current_file_sha = validate_document(current_path)
    if expected_stable_sha256:
        if not HEX64.fullmatch(expected_stable_sha256):
            refuse("EXPECTED_STABLE_SHA256_MALFORMED")
        if not hmac.compare_digest(base["stable_sha256"], expected_stable_sha256):
            refuse("STABLE_ANCHOR_MISMATCH",
                   "recorded=%s baseline=%s" % (expected_stable_sha256,
                                                base["stable_sha256"]))
    if base["identity"] != current["identity"]:
        print("MISMATCH: identity differs")
        return 1
    base_manifest = base["observation"]["kit_manifest_sha256"]
    current_manifest = current["observation"]["kit_manifest_sha256"]
    if base_manifest != current_manifest:
        print("KIT_PROVENANCE_CHANGED: baseline=%s current=%s"
              % (base_manifest, current_manifest))
    base_probe = base["observation"]["probe_sql_sha256"]
    current_probe = current["observation"]["probe_sql_sha256"]
    if base_probe != current_probe:
        print("PROBE_SQL_CHANGED: baseline=%s current=%s" % (base_probe, current_probe))
    if not hmac.compare_digest(base["stable_sha256"], current["stable_sha256"]):
        print("MISMATCH: stable_sha256 baseline=%s current=%s"
              % (base["stable_sha256"], current["stable_sha256"]))
        report_stable_diff(base["stable"], current["stable"])
        return 1
    print("VERIFY OK")
    print("BASELINE_FILE_SHA256=%s" % base_file_sha)
    print("CURRENT_FILE_SHA256=%s" % current_file_sha)
    print("STABLE_SHA256=%s" % current["stable_sha256"])
    return 0


def redact_file(path, service):
    if not os.path.exists(path):
        print("REDACTED_NOTHING")
        return
    try:
        raw = open(path, "rb").read()
    except OSError:
        refuse("REDACT_UNREADABLE", os.path.basename(path))
    text = raw.decode("utf-8", "replace")
    host, user = service["host"], service["user"]
    ref_match = re.fullmatch(r"postgres\.([a-z0-9]{20})", user)
    if ref_match:
        ref = ref_match.group(1)
    else:
        ref_match = re.fullmatch(r"db\.([a-z0-9]{20})\.supabase\.co", host)
        ref = ref_match.group(1) if ref_match else ""
    for value, token in ((user, "[redacted-user]"), (host, "[redacted-host]")):
        if value:
            text = text.replace(value, token)
    if ref:
        text = re.sub(r"\b%s\b" % re.escape(ref), "[redacted-ref]", text)
    _atomic_write(path, text.encode("utf-8"), 0o600)
    print("REDACTED")


def main(argv):
    parser = argparse.ArgumentParser(prog="evidence_tool.py")
    sub = parser.add_subparsers(dest="command", required=True)

    build = sub.add_parser("build")
    build.add_argument("--probe", required=True)
    build.add_argument("--target", required=True)
    build.add_argument("--manifest-sha", required=True)
    build.add_argument("--probe-sql-sha", required=True)
    build.add_argument("--expected-db", default="postgres")
    build.add_argument("--expected-role", default="postgres")
    build.add_argument("--expected-system-id", default="")
    build.add_argument("--out", required=True)

    verify = sub.add_parser("verify")
    verify.add_argument("baseline")
    verify.add_argument("current")
    verify.add_argument("--expected-stable-sha256", default="")

    check_doc = sub.add_parser("check-document")
    check_doc.add_argument("--document", required=True)
    check_doc.add_argument("--expected-file-sha256", default="")

    identity = sub.add_parser("identity")
    identity.add_argument("--probe", required=True)
    identity.add_argument("--expected-db", default="postgres")
    identity.add_argument("--expected-role", default="postgres")
    identity.add_argument("--expected-system-id", default="")

    config = sub.add_parser("check-config")
    config.add_argument("mode", choices=("validate", "target"))
    config.add_argument("--service-file", required=True)
    config.add_argument("--service", required=True)
    config.add_argument("--passfile", default="")
    config.add_argument("--expected-ref-fp", default="")
    config.add_argument("--expected-ca-sha256", default="")
    config.add_argument("--out", default="")

    redact = sub.add_parser("redact")
    redact.add_argument("--file", required=True)
    redact.add_argument("--service-file", required=True)
    redact.add_argument("--service", required=True)

    link = sub.add_parser("link-guard")
    link.add_argument("--file", action="append", default=[])

    ref = sub.add_parser("ref-fp")
    ref.add_argument("--env", required=True)

    args = parser.parse_args(argv)
    try:
        if args.command == "build":
            probe_raw = open(args.probe, "rb").read()
            target_raw = open(args.target, "rb").read()
            document = build_document(probe_raw, target_raw, args.manifest_sha,
                                      args.probe_sql_sha, args.expected_db,
                                      args.expected_role, args.expected_system_id)
            file_sha = write_document(document, args.out)
            print("DOCUMENT=%s" % args.out)
            print("SHA256=%s" % file_sha)
            print("STABLE_SHA256=%s" % document["stable_sha256"])
            return 0
        if args.command == "verify":
            return verify_documents(args.baseline, args.current,
                                    args.expected_stable_sha256)
        if args.command == "check-document":
            document, file_sha = validate_document(args.document,
                                                   args.expected_file_sha256)
            print("DOCUMENT_OK file_sha256=%s stable_sha256=%s"
                  % (file_sha, document["stable_sha256"]))
            return 0
        if args.command == "identity":
            probe = parse_json(open(args.probe, "rb").read(), "PROBE")
            require_keys(probe, PROBE_KEYS, "PROBE")
            assert_probe_identity(probe, args.expected_db, args.expected_role,
                                  args.expected_system_id)
            print("IDENTITY_OK system_identifier_fp=%s"
                  % hashlib.sha256(probe["system_identifier"].encode()).hexdigest()[:12])
            return 0
        if args.command == "check-config":
            service = load_service(args.service_file, args.service)
            if args.mode == "validate":
                if not args.passfile:
                    refuse("GUARD_USAGE")
                check_passfile(load_passfile(args.passfile), service)
                print("PASSFILE_OK")
                return 0
            if not args.expected_ref_fp:
                refuse("GUARD_USAGE")
            target = check_target(service, args.expected_ref_fp,
                                  args.expected_ca_sha256)
            if args.out:
                _atomic_write(args.out, canonical_bytes(target) + b"\n", 0o600)
            print("TARGET_OK kind=%s host_fp=%s user_fp=%s"
                  % (target["kind"],
                     hashlib.sha256(service["host"].encode()).hexdigest()[:12],
                     hashlib.sha256(service["user"].encode()).hexdigest()[:12]))
            return 0
        if args.command == "redact":
            service = load_service(args.service_file, args.service)
            redact_file(args.file, service)
            return 0
        if args.command == "link-guard":
            if not args.file:
                refuse("GUARD_USAGE")
            for path in args.file:
                try:
                    lines = open(path, "r", encoding="utf-8").read().splitlines()
                except OSError:
                    refuse("LINK_GUARD_UNREADABLE", os.path.basename(path))
                flag = "-" + "-linked"
                for number, line in enumerate(lines, 1):
                    stripped = line.lstrip()
                    if stripped.startswith(("#", "--", "<!--", "*", "/*")):
                        continue
                    if (re.search(r"\bsupabase\b.*" + re.escape(flag), line)
                            or re.search(re.escape(flag) + r"\b", line)):
                        refuse("LINK_GUARD_MATCH",
                               "%s:%d" % (os.path.basename(path), number))
            print("LINK_GUARD_OK")
            return 0
        if args.command == "ref-fp":
            try:
                raw = open(args.env, "r", encoding="utf-8").read()
            except OSError:
                print("REF_NOT_FOUND")
                return 3
            match = re.search(r"^SUPABASE_URL=https://([a-z0-9]{20})\.supabase\.co$",
                              raw, re.M)
            if not match:
                print("REF_NOT_FOUND")
                return 3
            print(hashlib.sha256(match.group(1).encode()).hexdigest()[:12])
            return 0
        refuse("GUARD_USAGE")
    except Refusal as exc:
        print(exc.code + (": " + exc.detail if exc.detail else ""))
        return 4
    except OSError:
        print("GUARD_INTERNAL")
        return 2
    except Exception:
        print("GUARD_INTERNAL")
        return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
