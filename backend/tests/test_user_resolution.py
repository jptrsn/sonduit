"""X-Remote-User-Id resolution (invariant 7)."""

from app.db.users import DEFAULT_USER_ID, resolve_user_id


def test_header_value_is_the_stable_user_id():
    uid = "550e8400-e29b-41d4-a716-446655440000"
    assert resolve_user_id(uid) == uid


def test_header_value_is_stripped():
    assert resolve_user_id("  alice  ") == "alice"


def test_missing_header_resolves_to_default_user():
    assert resolve_user_id(None) == DEFAULT_USER_ID


def test_blank_header_resolves_to_default_user():
    assert resolve_user_id("   ") == DEFAULT_USER_ID
