"""M67H — the ONE rule for a reviewer-supplied connection identifier.

The identifier becomes part of a local filename
(``<connection_id>-fabrication.pdf``), so it must be a single safe path
segment. It is never a path: a value carrying ``/``, ``\\``, a leading ``.``
or ``..``, whitespace, a control character or an absolute path is REFUSED
rather than rewritten.

The rule is deliberately the artifact layer's own segment rule (M67G's
``_SEGMENT``): one leading alphanumeric, then letters/digits/``.``/``_``/
``:``/``-``, at most 200 characters. It accepts every legitimate identifier
in the corpus (``C-1``, ``RP-0009``, ``CONN-ARKLES-001``,
``CONN-SARSFIELD-002-VIEW-BB``, UUID-shaped ids) and rejects the hostile
forms. Refusing rather than sanitising keeps filenames deterministic and
keeps the recorded identity equal to the drawn identity.
"""
from __future__ import annotations

import re

#: The maximum length of one connection identifier / path segment.
MAX_CONNECTION_IDENTIFIER_LENGTH = 200

#: One safe filename segment. The leading alphanumeric excludes ``.`` and
#: ``..`` for free; the allowlist contains no path separator of either kind.
CONNECTION_IDENTIFIER_PATTERN = re.compile(
    r"\A[A-Za-z0-9][A-Za-z0-9._:-]{0,%d}\Z"
    % (MAX_CONNECTION_IDENTIFIER_LENGTH - 1)
)


def is_safe_connection_identifier(value: object) -> bool:
    """True when ``value`` is one safe connection-identifier segment."""
    return isinstance(value, str) and bool(CONNECTION_IDENTIFIER_PATTERN.match(value))


def _describe(value: object) -> str:
    """A short, printable rendering for a refusal message (never a log injection)."""
    if not isinstance(value, str):
        return f"a {type(value).__name__}"
    shown = "".join(char if 32 <= ord(char) < 127 else "?" for char in value[:64])
    return repr(shown) + ("..." if len(value) > 64 else "")


def validate_connection_identifier(value: object) -> str:
    """Return ``value`` when it is one safe segment, else raise ``ValueError``.

    The refusal names the rule and the value, never a path the value could
    forge: the description is truncated and stripped to printable ASCII.
    """
    if not is_safe_connection_identifier(value):
        raise ValueError(
            "connection identity must be a single safe identifier segment "
            "(no '/', no '\\\\', no leading '.', no whitespace or control "
            f"characters, at most {MAX_CONNECTION_IDENTIFIER_LENGTH} characters, "
            f"starting with a letter or a digit); got {_describe(value)}"
        )
    return value  # type: ignore[return-value]


__all__ = [
    "CONNECTION_IDENTIFIER_PATTERN",
    "MAX_CONNECTION_IDENTIFIER_LENGTH",
    "is_safe_connection_identifier",
    "validate_connection_identifier",
]
