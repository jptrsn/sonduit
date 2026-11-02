"""Subsonic system methods (unit-01-rest-envelope-auth, Step 1 red tests).

Pins the frozen system payloads: ping (no payload key), getLicense,
getOpenSubsonicExtensions, tokenInfo (apiKey-only, R4), getUser (exact role
table, foreign username 50, missing username param 10 per R12),
getScanStatus (live track count), and the startScan/getAvatar stubs.
Also spot-checks bare-vs-prefixed path duality for ping and getLicense.

Imports ``app.db.subsonic_credentials`` (Step 3) — the import failure IS the
red run (TDD).
"""

from app.db import get_or_insert_track
from app.db.subsonic_credentials import upsert_bootstrap

USERNAME = "alice"
PASSWORD = "sesame"
KEY_A = "a" * 40
ENVELOPE_KEYS = {"status", "version", "type", "serverVersion", "serverUrl", "openSubsonic"}
LICENSE = {
    "valid": True,
    "email": "sonduit@localhost",
    "licenseExpires": "2099-01-01T00:00:00Z",
    "allowedDownloads": 500,
}
EXTENSIONS = [
    {"name": "formPost", "versions": [1]},
    {"name": "apiKeyAuthentication", "versions": [1]},
]
USER = {
    "username": USERNAME,
    "email": "",
    "folder": [1],
    "scrobblingEnabled": True,
    "adminRole": False,
    "settingsRole": True,
    "downloadRole": True,
    "uploadRole": False,
    "playlistRole": True,
    "coverArtRole": False,
    "commentRole": True,
    "podcastRole": False,
    "streamRole": True,
    "jukeboxRole": False,
    "shareRole": False,
}


async def _seed(client):
    await upsert_bootstrap(client.app.state.db, "default", USERNAME, PASSWORD, [KEY_A])


def _query(**auth):
    merged = {"v": "1.16.1", "c": "test", "u": USERNAME, "p": PASSWORD}
    merged.update(auth)
    return {k: v for k, v in merged.items() if v is not None}


async def _ok(client, path="/rest/ping", **auth):
    await _seed(client)
    response = client.get(path, params=_query(**auth))
    assert response.status_code == 200, response.status_code
    body = response.json()["subsonic-response"]
    assert body["status"] == "ok", body
    return body


async def _fail(client, path, code, **auth):
    await _seed(client)
    control = client.get("/rest/ping", params=_query())
    assert control.json()["subsonic-response"]["status"] == "ok"  # two-claim control
    response = client.get(path, params=_query(**auth))
    assert response.status_code == 200
    body = response.json()["subsonic-response"]
    assert body["status"] == "failed"
    assert body["error"]["code"] == code, body["error"]
    return body


# --- system payloads ------------------------------------------------------------


async def test_ping_has_no_payload_key(client):
    body = await _ok(client)
    assert set(body) == ENVELOPE_KEYS


async def test_get_license_exact(client):
    body = await _ok(client, "/rest/getLicense")
    assert set(body) == ENVELOPE_KEYS | {"license"}
    assert body["license"] == LICENSE


async def test_get_open_subsonic_extensions_exact(client):
    body = await _ok(client, "/rest/getOpenSubsonicExtensions")
    assert body["openSubsonicExtensions"] == EXTENSIONS


async def test_token_info_for_api_key_request(client):
    await _seed(client)
    response = client.get("/rest/tokenInfo", params=_query(u=None, p=None, apiKey=KEY_A))
    assert response.status_code == 200
    body = response.json()["subsonic-response"]
    assert body["status"] == "ok", body
    assert body["tokenInfo"] == {"username": USERNAME}


async def test_token_info_with_password_auth_42(client):
    await _fail(client, "/rest/tokenInfo", 42)


async def test_get_user_exact_role_table(client):
    body = await _ok(client, "/rest/getUser", username=USERNAME)
    assert set(body["user"]) == set(USER)
    assert body["user"] == USER


async def test_get_user_foreign_username_50(client):
    await _fail(client, "/rest/getUser", 50, username="bob")


async def test_get_user_own_username_match_is_case_insensitive(client):
    """The own/foreign comparison mirrors the NOCASE credential lookup: u and
    ?username may differ in case from the stored username and still be "own"."""
    body = await _ok(client, "/rest/getUser", u="Alice", username="Alice")
    assert body["user"]["username"] == USERNAME  # the credential's exact spelling
    await _fail(client, "/rest/getUser", 50, u="Alice", username="Mallory")


async def test_get_user_missing_username_param_10(client):
    await _fail(client, "/rest/getUser", 10, username=None)


async def test_get_scan_status_counts_tracks(client):
    db = client.app.state.db
    for n in range(3):
        await get_or_insert_track(
            db,
            "spotify",
            f"trk-{n}",
            {"title": f"T{n}", "artist": "A", "album": "Al", "duration": 100 + n},
        )
    body = await _ok(client, "/rest/getScanStatus")
    assert body["scanStatus"] == {"scanning": False, "count": 3}


async def test_start_scan_stub_code_0(client):
    await _fail(client, "/rest/startScan", 0)


async def test_get_avatar_stub_code_70(client):
    await _fail(client, "/rest/getAvatar", 70)


# --- bare/prefixed duality spot-check (full matrix lives in the envelope file) --


async def test_ping_identical_bare_and_prefixed(client):
    await _seed(client)
    bare = client.get("/rest/ping", params=_query())
    prefixed = client.get(
        "/api/sonduit/rest/ping", params=_query(), headers={"X-Ingress-Path": "/api/sonduit"}
    )
    assert bare.status_code == prefixed.status_code == 200
    bare_body = dict(bare.json()["subsonic-response"])
    prefixed_body = dict(prefixed.json()["subsonic-response"])
    assert bare_body.pop("serverUrl") == "http://testserver"
    assert prefixed_body.pop("serverUrl") == "http://testserver/api/sonduit"
    assert bare_body == prefixed_body


async def test_get_license_identical_bare_and_prefixed(client):
    await _seed(client)
    bare = client.get("/rest/getLicense", params=_query())
    prefixed = client.get(
        "/api/sonduit/rest/getLicense",
        params=_query(),
        headers={"X-Ingress-Path": "/api/sonduit"},
    )
    assert bare.status_code == prefixed.status_code == 200
    bare_body = dict(bare.json()["subsonic-response"])
    prefixed_body = dict(prefixed.json()["subsonic-response"])
    bare_body.pop("serverUrl")
    prefixed_body.pop("serverUrl")
    assert bare_body == prefixed_body
    assert bare_body["license"] == LICENSE
