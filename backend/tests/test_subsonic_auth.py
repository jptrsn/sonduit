"""Subsonic authentication (unit-01-rest-envelope-auth, Step 1 red tests).

Pins the frozen auth matrix: clear-text/``enc:`` passwords, salt+token
(MD5, case-insensitive), apiKey, mechanism-combination rejections (43),
missing/unknown credential codes (40/44), missing common params (10), all
inside an HTTP-200 failure envelope; plus lifespan credential bootstrap
from SUBSONIC_* env (R6/R8) and identity-from-credential (never header).

Imports ``app.db.subsonic_credentials`` (Step 3) — the import failure IS the
red run (TDD).
"""

import hashlib

from fastapi.testclient import TestClient

from app.db.subsonic_credentials import (
    create_api_key_hash,
    get_by_api_key,
    get_by_username,
    upsert_bootstrap,
)
from app.main import create_app
from tests.ma_fixtures import MockMA

USERNAME = "alice"
PASSWORD = "sesame"
KEY_A = "a" * 40
KEY_B = "b" * 40
_ROW_KEYS = {
    "user_id",
    "username",
    "password_secret",
    "api_key_hash",
    "created_at",
    "updated_at",
}


async def _seed(client):
    await upsert_bootstrap(client.app.state.db, "default", USERNAME, PASSWORD, [KEY_A, KEY_B])


def _query(**auth):
    """Query params with the common v/c present; a None value drops the key."""
    merged = {"v": "1.16.1", "c": "test"}
    merged.update(auth)
    return {k: v for k, v in merged.items() if v is not None}


async def _ok(client, **auth):
    """Seed, then pin /rest/ping answering ok for these auth params."""
    await _seed(client)
    response = client.get("/rest/ping", params=_query(**auth))
    assert response.status_code == 200
    body = response.json()["subsonic-response"]
    assert body["status"] == "ok", body
    return body


async def _fail(client, code, **auth):
    """Seed, control-ping (two-claim rule), then pin the failing code at 200."""
    await _seed(client)
    control = client.get("/rest/ping", params=_query(u=USERNAME, p=PASSWORD))
    assert control.status_code == 200
    assert control.json()["subsonic-response"]["status"] == "ok"
    response = client.get("/rest/ping", params=_query(**auth))
    assert response.status_code == 200
    body = response.json()["subsonic-response"]
    assert body["status"] == "failed"
    assert body["error"]["code"] == code, body["error"]
    return body


def _token(salt):
    return hashlib.md5((PASSWORD + salt).encode("utf-8")).hexdigest()


# --- password mechanisms ------------------------------------------------------


async def test_clear_text_password_ok(client):
    body = await _ok(client, u=USERNAME, p=PASSWORD)
    assert body["status"] == "ok"


async def test_enc_hex_password_ok(client):
    enc = "enc:" + PASSWORD.encode("utf-8").hex()
    await _ok(client, u=USERNAME, p=enc)


async def test_wrong_password_40(client):
    await _fail(client, 40, u=USERNAME, p="not-sesame")


async def test_unknown_username_40(client):
    await _fail(client, 40, u="bob", p=PASSWORD)


# --- salt + token -------------------------------------------------------------


async def test_salt_token_ok(client):
    await _ok(client, u=USERNAME, s="x9zK3", t=_token("x9zK3"))


async def test_salt_token_uppercase_hex_ok(client):
    await _ok(client, u=USERNAME, s="x9zK3", t=_token("x9zK3").upper())


async def test_wrong_token_40(client):
    await _fail(client, 40, u=USERNAME, s="x9zK3", t=_token("other-salt"))


async def test_non_ascii_token_40_not_500(client):
    """F9 (D1): a non-ASCII ``t`` must answer the 40 envelope, not escape as a
    raw 500 (hmac.compare_digest raises TypeError on non-ASCII str)."""
    await _seed(client)
    control = client.get("/rest/ping", params=_query(u=USERNAME, s="salt", t=_token("salt")))
    assert control.status_code == 200
    assert control.json()["subsonic-response"]["status"] == "ok"
    response = client.get("/rest/ping", params=_query(u=USERNAME, s="salt", t="café"))
    assert response.status_code == 200, response.status_code
    body = response.json()["subsonic-response"]
    assert body["status"] == "failed"
    assert body["error"]["code"] == 40


# --- blank-secret trap (G4) -----------------------------------------------------


async def test_blank_secret_never_authenticates_password_or_token(client):
    """A row with password_secret == "" (reachable by any future writer of
    the table — intent 9 — even though lifespan guards blank today) must not
    authenticate on the public constants md5(""): both the empty-password
    and the empty-salt+constant-token probes get the 40 envelope, raised
    BEFORE any comparison. The apiKey path never reads the secret, so it
    stays open (proof below, plus an ok-control ping)."""
    key = "d" * 40
    await upsert_bootstrap(client.app.state.db, "default", "emptyuser", "", [key])
    empty_md5 = hashlib.md5(b"").hexdigest()
    for probe in (
        {"u": "emptyuser", "p": ""},
        {"u": "emptyuser", "s": "", "t": empty_md5},
        {"u": "emptyuser", "s": "salt", "t": hashlib.md5(b"salt").hexdigest()},
    ):
        response = client.get("/rest/ping", params=_query(**probe))
        assert response.status_code == 200, (probe, response.status_code)
        body = response.json()["subsonic-response"]
        assert body["status"] == "failed", (probe, body)
        assert body["error"]["code"] == 40, (probe, body["error"])
    api_key = client.get("/rest/ping", params=_query(apiKey=key))
    assert api_key.status_code == 200
    assert api_key.json()["subsonic-response"]["status"] == "ok"
    await upsert_bootstrap(client.app.state.db, "default", USERNAME, PASSWORD, [KEY_B])
    control = client.get("/rest/ping", params=_query(u=USERNAME, p=PASSWORD))
    assert control.json()["subsonic-response"]["status"] == "ok"


# --- apiKey --------------------------------------------------------------------


async def test_api_key_without_username_ok(client):
    await _ok(client, apiKey=KEY_A)


async def test_api_key_with_username_43(client):
    await _fail(client, 43, apiKey=KEY_A, u=USERNAME)


async def test_unknown_api_key_44(client):
    await _fail(client, 44, apiKey="c" * 40)


# --- mechanism combinations (R5) ------------------------------------------------


async def test_password_and_token_together_43(client):
    await _fail(client, 43, u=USERNAME, p=PASSWORD, s="x9zK3", t=_token("x9zK3"))


async def test_api_key_and_password_together_43(client):
    await _fail(client, 43, apiKey=KEY_A, u=USERNAME, p=PASSWORD)


async def test_no_credentials_40(client):
    await _fail(client, 40, u=USERNAME)


async def test_lone_token_40(client):
    await _fail(client, 40, u=USERNAME, t=_token("x9zK3"))


async def test_lone_salt_40(client):
    await _fail(client, 40, u=USERNAME, s="x9zK3")


# --- common params required (code 10) -------------------------------------------


async def test_missing_version_10(client):
    await _fail(client, 10, u=USERNAME, p=PASSWORD, v=None)


async def test_missing_client_name_10(client):
    await _fail(client, 10, u=USERNAME, p=PASSWORD, c=None)


async def test_missing_username_without_api_key_10(client):
    await _fail(client, 10, p=PASSWORD)


# --- credentials repo surface (frozen, Step 3) ---------------------------------


def test_create_api_key_hash_is_sha256_hexdigest():
    digest = create_api_key_hash("some-key")
    assert digest == hashlib.sha256(b"some-key").hexdigest()
    assert len(digest) == 64


async def test_upsert_bootstrap_row_shape_and_case_insensitive_lookup(db):
    await upsert_bootstrap(db, "default", USERNAME, PASSWORD, [KEY_A])
    rows = await db.query("SELECT * FROM subsonic_credentials")
    assert len(rows) == 1
    assert set(rows[0]) == _ROW_KEYS
    assert rows[0]["user_id"] == "default"
    assert rows[0]["username"] == USERNAME
    row = await get_by_username(db, "ALICE")
    assert row is not None
    assert row["username"] == USERNAME
    assert row["api_key_hash"] == create_api_key_hash(KEY_A)


async def test_get_by_api_key(db):
    await upsert_bootstrap(db, "default", USERNAME, PASSWORD, [KEY_A])
    row = await get_by_api_key(db, KEY_A)
    assert row is not None
    assert row["username"] == USERNAME
    assert await get_by_api_key(db, "z" * 40) is None


async def test_app_db_re_exports_credentials_api():
    import app.db as db_module

    for name in ("upsert_bootstrap", "get_by_username", "get_by_api_key", "create_api_key_hash"):
        assert callable(getattr(db_module, name, None)), name


# --- lifespan bootstrap from env (R6/R8) -----------------------------------------


def _env(monkeypatch, *, username=None, password=None, keys=None):
    for name in ("SUBSONIC_USERNAME", "SUBSONIC_PASSWORD", "SUBSONIC_API_KEYS"):
        monkeypatch.delenv(name, raising=False)
    if username is not None:
        monkeypatch.setenv("SUBSONIC_USERNAME", username)
    if password is not None:
        monkeypatch.setenv("SUBSONIC_PASSWORD", password)
    if keys is not None:
        monkeypatch.setenv("SUBSONIC_API_KEYS", keys)


def _start(db_path, mock=None):
    """Own TestClient: lifespan reads the SUBSONIC_* env at startup (R8)."""
    return TestClient(create_app(db_path=db_path, ma_client=(mock or MockMA()).client()))


async def test_bootstrap_from_env_creates_row(tmp_path, monkeypatch):
    _env(monkeypatch, username=USERNAME, password=PASSWORD, keys=KEY_A)
    with _start(tmp_path / "sonduit.db") as client:
        rows = await client.app.state.db.query("SELECT * FROM subsonic_credentials")
        response = client.get("/rest/ping", params=_query(u=USERNAME, p=PASSWORD))
    assert len(rows) == 1
    row = rows[0]
    assert row["user_id"] == "default"
    assert row["username"] == USERNAME
    assert row["password_secret"] == PASSWORD
    assert row["api_key_hash"] == create_api_key_hash(KEY_A)
    assert row["created_at"] and row["updated_at"]
    assert response.json()["subsonic-response"]["status"] == "ok"


async def test_bootstrap_upsert_rerun_keeps_single_row(tmp_path, monkeypatch):
    _env(monkeypatch, username=USERNAME, password=PASSWORD, keys=KEY_A)
    db_path = tmp_path / "sonduit.db"
    with _start(db_path):
        pass
    with _start(db_path) as client:  # restart re-upserts ON CONFLICT(username)
        rows = await client.app.state.db.query("SELECT * FROM subsonic_credentials")
    assert len(rows) == 1


async def test_bootstrap_absent_no_rows_and_all_rest_40(tmp_path, monkeypatch):
    _env(monkeypatch)
    with _start(tmp_path / "sonduit.db") as client:
        rows = await client.app.state.db.query("SELECT * FROM subsonic_credentials")
        assert rows == []
        for path, extra in (
            ("/rest/ping", {}),
            ("/rest/getLicense", {}),
            ("/rest/getUser", {"username": USERNAME}),
        ):
            response = client.get(path, params=_query(u=USERNAME, p=PASSWORD, **extra))
            assert response.status_code == 200
            body = response.json()["subsonic-response"]
            assert body["status"] == "failed"
            assert body["error"]["code"] == 40, path


async def test_bootstrap_short_api_keys_skipped(tmp_path, monkeypatch):
    _env(monkeypatch, username=USERNAME, password=PASSWORD, keys="x" * 31)
    with _start(tmp_path / "sonduit.db") as client:
        rows = await client.app.state.db.query("SELECT * FROM subsonic_credentials")
    assert len(rows) == 1  # username+password valid: row is still created (R6)
    assert not rows[0]["api_key_hash"]


async def test_bootstrap_thirty_two_char_api_key_kept(tmp_path, monkeypatch):
    """Admit side of the ≥32-char boundary (R6): 32 chars is kept, not skipped."""
    key = "x" * 32
    _env(monkeypatch, username=USERNAME, password=PASSWORD, keys=key)
    with _start(tmp_path / "sonduit.db") as client:
        rows = await client.app.state.db.query("SELECT * FROM subsonic_credentials")
    assert len(rows) == 1
    assert rows[0]["api_key_hash"] == create_api_key_hash(key)


async def test_bootstrap_username_without_password_no_row(tmp_path, monkeypatch):
    _env(monkeypatch, username=USERNAME, password="")
    with _start(tmp_path / "sonduit.db") as client:
        rows = await client.app.state.db.query("SELECT * FROM subsonic_credentials")
        assert rows == []
        response = client.get("/rest/ping", params=_query(u=USERNAME, p=PASSWORD))
    assert response.json()["subsonic-response"]["error"]["code"] == 40


async def test_bootstrap_and_auth_work_while_ma_down(tmp_path, monkeypatch):
    _env(monkeypatch, username=USERNAME, password=PASSWORD, keys=KEY_A)
    with _start(tmp_path / "sonduit.db", MockMA(fail="connect")) as client:
        assert client.get("/api/health").status_code == 200
        response = client.get("/rest/ping", params=_query(u=USERNAME, p=PASSWORD))
    assert response.json()["subsonic-response"]["status"] == "ok"


# --- identity is the credential, never a header -----------------------------------


async def test_identity_is_credential_not_remote_user_header(client):
    await _seed(client)
    response = client.get(
        "/rest/getUser",
        params=_query(u=USERNAME, p=PASSWORD, username=USERNAME),
        headers={"X-Remote-User-Id": "victim"},
    )
    body = response.json()["subsonic-response"]
    assert body["status"] == "ok", body
    assert body["user"]["username"] == USERNAME
