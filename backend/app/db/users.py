"""User resolution from the Ingress identity header (invariant 7)."""

REMOTE_USER_HEADER = "X-Remote-User-Id"
DEFAULT_USER_ID = "default"


def resolve_user_id(header_value: str | None) -> str:
    """Stable user_id from the header; a missing or blank header resolves to
    the single default user (single-user installs send no identity)."""
    if header_value is None:
        return DEFAULT_USER_ID
    value = header_value.strip()
    return value or DEFAULT_USER_ID
