"""Subsonic REST envelope (unit-01-rest-envelope-auth, Step 1 red tests).

Pins the frozen envelope contract: the single ``subsonic-response`` success
and failure shapes, ``serverUrl`` composition (invariant 14 duality +
X-Forwarded-Proto/Host, R9), ``.view`` suffix parity, ``f`` selection
(json/jsonp/xml), formPost bodies, ``params()`` merge semantics (R1), and
unknown-method dispatch (R2/R3: 404/0 only for authenticated callers).

These tests import modules Step 2 creates (``app.subsonic.envelope``,
``app.subsonic.router``) and the credentials repo Step 3 creates — the
import failure IS the red run (TDD).
"""

import inspect
import json

from starlette.requests import Request

from app.db.subsonic_credentials import upsert_bootstrap
from app.subsonic.envelope import SubsonicError, ok, params

USERNAME = "alice"
PASSWORD = "sesame"
API_KEYS = ["a" * 40, "b" * 40]
ENVELOPE_KEYS = {"status", "version", "type", "serverVersion", "serverUrl", "openSubsonic"}
INGRESS = {"X-Ingress-Path": "/api/sonduit"}


async def _seed(client):
    """Seed the credential the shared client fixture's app will authenticate."""
    await upsert_bootstrap(client.app.state.db, "default", USERNAME, PASSWORD, API_KEYS)


def auth_params(**extra):
    """Common auth query params (u/v/c/p); a None value drops the key."""
    merged = {"u": USERNAME, "v": "1.16.1", "c": "test", "p": PASSWORD}
    merged.update(extra)
    return {k: v for k, v in merged.items() if v is not None}


def _body(response):
    """Envelope body, pinning the contract's HTTP-200-for-failures rule."""
    assert response.status_code == 200, response.status_code
    return response.json()["subsonic-response"]


def _ok_body(client, path="/rest/ping", **extra):
    body = _body(client.get(path, params=auth_params(**extra)))
    assert body["status"] == "ok", body
    return body


# --- envelope shapes ---------------------------------------------------------


async def test_ping_success_envelope_exact_keys(client):
    await _seed(client)
    body = _ok_body(client)
    assert set(body) == ENVELOPE_KEYS
    assert body["version"] == "1.16.1"
    assert body["type"] == "sonduit"
    assert body["serverVersion"] == "1.0.0"
    assert body["openSubsonic"] is True


async def test_failed_envelope_shape(client):
    await _seed(client)
    _ok_body(client)  # two-claim control: same harness/route succeeds on valid creds
    body = _body(client.get("/rest/ping", params=auth_params(p="wrong")))
    assert body["status"] == "failed"
    assert set(body) == ENVELOPE_KEYS | {"error"}
    assert body["version"] == "1.16.1"
    assert body["type"] == "sonduit"
    assert body["serverVersion"] == "1.0.0"
    assert body["openSubsonic"] is True
    assert isinstance(body["serverUrl"], str) and body["serverUrl"]
    assert body["error"]["code"] == 40
    assert isinstance(body["error"]["message"], str) and body["error"]["message"]


# --- serverUrl (invariant 14, R9) --------------------------------------------


async def test_server_url_bare(client):
    await _seed(client)
    assert _ok_body(client)["serverUrl"] == "http://testserver"


async def test_server_url_ingress_header_bare_path(client):
    await _seed(client)
    body = _body(client.get("/rest/ping", params=auth_params(), headers=INGRESS))
    assert body["status"] == "ok"
    assert body["serverUrl"] == "http://testserver/api/sonduit"


async def test_server_url_prefixed_path_is_duality(client):
    """Invariant 14 duality: header + bare path and header + full prefixed
    path are the same request — identical body and identical serverUrl."""
    await _seed(client)
    bare = client.get("/rest/ping", params=auth_params(), headers=INGRESS)
    prefixed = client.get("/api/sonduit/rest/ping", params=auth_params(), headers=INGRESS)
    assert _body(bare)["status"] == "ok"
    assert prefixed.status_code == 200
    assert prefixed.json() == bare.json()
    assert prefixed.json()["subsonic-response"]["serverUrl"] == "http://testserver/api/sonduit"


async def test_server_url_trailing_slash_normalised(client):
    await _seed(client)
    body = _body(
        client.get("/rest/ping", params=auth_params(), headers={"X-Ingress-Path": "api/sonduit/"})
    )
    assert body["status"] == "ok"
    assert body["serverUrl"] == "http://testserver/api/sonduit"
    assert not body["serverUrl"].endswith("/")


async def test_server_url_forwarded_headers(client):
    await _seed(client)
    headers = {"X-Forwarded-Proto": "https", "X-Forwarded-Host": "example.com:8123"}
    body = _body(client.get("/rest/ping", params=auth_params(), headers=headers))
    assert body["status"] == "ok"
    assert body["serverUrl"] == "https://example.com:8123"
    # First value of a comma-separated forwarded-proto list wins (R9).
    headers = {"X-Forwarded-Proto": "https, http", "X-Forwarded-Host": "example.com:8123"}
    body = _body(
        client.get(
            "/rest/ping", params=auth_params(), headers={**headers, "X-Ingress-Path": "/api/x"}
        )
    )
    assert body["serverUrl"] == "https://example.com:8123/api/x"


async def test_server_url_forwarded_host_list_first_value(client):
    """X-Forwarded-Host is normalised like X-Forwarded-Proto: first list value."""
    await _seed(client)
    headers = {
        "X-Forwarded-Proto": "https, http",
        "X-Forwarded-Host": "a.example.com:8443, b.example.com",
    }
    body = _body(client.get("/rest/ping", params=auth_params(), headers=headers))
    assert body["serverUrl"].startswith("https://a.example.com:8443")


async def test_server_url_blank_forwarded_proto_falls_back(client):
    """G3: a whitespace-only X-Forwarded-Proto must not yield "://host" —
    blank forwarded values fall back to the request URL scheme."""
    await _seed(client)
    headers = {"X-Forwarded-Proto": " ", "X-Forwarded-Host": "example.com"}
    body = _body(client.get("/rest/ping", params=auth_params(), headers=headers))
    assert body["serverUrl"] == "http://example.com"


async def test_server_url_blank_forwarded_host_falls_back(client):
    """G3: an only-blank/only-comma X-Forwarded-Host must not yield "http:" —
    it falls back to the Host header."""
    await _seed(client)
    headers = {"X-Forwarded-Proto": "https", "X-Forwarded-Host": " , "}
    body = _body(client.get("/rest/ping", params=auth_params(), headers=headers))
    assert body["serverUrl"] == "https://testserver"


# --- .view parity, f selection, formPost -------------------------------------


async def test_view_suffix_parity(client):
    await _seed(client)
    plain = client.get("/rest/ping", params=auth_params())
    viewed = client.get("/rest/ping.view", params=auth_params())
    assert _body(plain)["status"] == "ok"
    assert viewed.status_code == 200
    assert viewed.text == plain.text
    assert (
        viewed.json()["subsonic-response"]["serverUrl"]
        == plain.json()["subsonic-response"]["serverUrl"]
    )


async def test_f_xml_rejected(client):
    await _seed(client)
    _ok_body(client)  # control
    body = _body(client.get("/rest/ping", params=auth_params(f="xml")))
    assert body["status"] == "failed"
    assert body["error"]["code"] == 0
    assert body["error"]["message"] == "XML output not supported"


async def test_f_jsonp_without_callback_rejected(client):
    await _seed(client)
    _ok_body(client)  # control
    body = _body(client.get("/rest/ping", params=auth_params(f="jsonp")))
    assert body["status"] == "failed"
    assert body["error"]["code"] == 0


async def test_f_jsonp_wraps_callback(client):
    await _seed(client)
    response = client.get("/rest/ping", params=auth_params(f="jsonp", callback="cb"))
    assert response.status_code == 200
    text = response.text
    assert text.startswith("cb(") and text.endswith(")")
    assert response.headers["content-type"].startswith("application/javascript")
    inner = json.loads(text[len("cb(") : -1])
    assert inner["subsonic-response"]["status"] == "ok"


async def test_f_jsonp_invalid_callback_name_rejected(client):
    """Defense-in-depth (R10): a non-identifier callback is refused, error 0."""
    await _seed(client)
    _ok_body(client)  # control
    body = _body(client.get("/rest/ping", params=auth_params(f="jsonp", callback="bad-name(")))
    assert body["status"] == "failed"
    assert body["error"]["code"] == 0
    assert body["error"]["message"] == "JSONP callback must be a valid JavaScript identifier"


async def test_f_uppercase_xml_rejected(client):
    """G2: ``f`` is matched case-insensitively — ``f=XML`` gets the frozen
    error-0 refusal, not JSON output."""
    await _seed(client)
    _ok_body(client)  # control
    body = _body(client.get("/rest/ping", params=auth_params(f="XML")))
    assert body["status"] == "failed"
    assert body["error"]["code"] == 0
    assert body["error"]["message"] == "XML output not supported"


async def test_f_uppercase_jsonp_wraps_callback(client):
    """G2: ``f=JSONP&callback=cb`` wraps like the lowercase form (R10)."""
    await _seed(client)
    response = client.get("/rest/ping", params=auth_params(f="JSONP", callback="cb"))
    assert response.status_code == 200
    text = response.text
    assert text.startswith("cb(") and text.endswith(")")
    assert response.headers["content-type"].startswith("application/javascript")
    inner = json.loads(text[len("cb(") : -1])
    assert inner["subsonic-response"]["status"] == "ok"


async def test_f_absent_defaults_to_json(client):
    await _seed(client)
    response = client.get("/rest/ping", params=auth_params())
    assert response.json()["subsonic-response"]["status"] == "ok"


async def test_form_post_urlencoded_body(client):
    """formPost: urlencoded body params authenticate and dispatch (R1)."""
    await _seed(client)
    response = client.post("/rest/ping", data=auth_params())
    body = _body(response)
    assert body["status"] == "ok"


async def test_form_post_invalid_utf8_body_gets_envelope(client):
    """F10 (D1): a raw invalid-UTF-8 byte in a formPost body must fail inside
    the envelope (code 10/40), never as a raw 500 from strict decoding."""
    await _seed(client)
    control = client.post("/rest/ping", data=auth_params())  # two-claim control
    assert control.status_code == 200
    assert control.json()["subsonic-response"]["status"] == "ok"
    response = client.post(
        "/rest/ping",
        content=b"u=ali\xffce&v=1.16.1&c=test&p=sesame",
        headers={"content-type": "application/x-www-form-urlencoded"},
    )
    assert response.status_code == 200, response.status_code
    body = response.json()["subsonic-response"]
    assert body["status"] == "failed"
    assert body["error"]["code"] in (10, 40), body["error"]


async def test_body_jsonp_callback_not_wrapped(client):
    """F11 (A2): JSONP is a query-param (browser-GET) technique. A formPost
    body asking f=jsonp+callback renders plain JSON on BOTH success and
    failure (symmetric); a query-param callback still wraps (GET test above)."""
    await _seed(client)
    success = client.post("/rest/ping", data={**auth_params(), "f": "jsonp", "callback": "cb"})
    assert success.status_code == 200
    assert success.headers["content-type"].startswith("application/json")
    assert not success.text.startswith("cb(")
    assert success.json()["subsonic-response"]["status"] == "ok"
    failure = client.post(
        "/rest/ping", data={**auth_params(p="wrong"), "f": "jsonp", "callback": "cb"}
    )
    assert failure.status_code == 200
    assert failure.headers["content-type"].startswith("application/json")
    assert not failure.text.startswith("cb(")
    assert failure.json()["subsonic-response"]["status"] == "failed"


# --- params() unit (R1) -------------------------------------------------------


async def test_params_merges_query_then_form_last_wins():
    body = b"id=1&id=2"
    scope = {
        "type": "http",
        "method": "POST",
        "path": "/rest/getPlaylist",
        "headers": [
            (b"content-type", b"application/x-www-form-urlencoded"),
            (b"content-length", str(len(body)).encode()),
        ],
        "query_string": b"id=3&u=alice",
    }

    async def receive():
        return {"type": "http.request", "body": body, "more_body": False}

    merged = params(Request(scope, receive))
    if inspect.isawaitable(merged):
        merged = await merged
    assert callable(ok)  # the frozen success-builder is exported
    assert merged.getlist("id") == ["3", "1", "2"]  # query pairs first, then body order
    assert merged.get("id") == "2"  # scalar access is last-wins
    assert merged.get("u") == "alice"
    assert merged.get("nope") is None


def test_subsonic_error_carries_code_message_help():
    err = SubsonicError(40, "Wrong username or password")
    assert err.code == 40
    assert err.message == "Wrong username or password"
    assert err.help_url is None
    err = SubsonicError(0, "x", "https://sonduit.example/help")
    assert err.help_url == "https://sonduit.example/help"


# --- unknown method dispatch (R2/R3) ------------------------------------------


def _assert_failure(client, method, *, status, code, message=None):
    _ok_body(client)  # two-claim: the harness answers ping before we claim absence
    response = client.get(f"/rest/{method}", params=auth_params())
    assert response.status_code == status, (method, response.status_code)
    body = response.json()["subsonic-response"]
    assert body["status"] == "failed"
    assert body["error"]["code"] == code, (method, body["error"])
    if message is not None:
        assert body["error"]["message"] == message
    return body


async def test_unknown_method_authenticated_404_code0(client):
    await _seed(client)
    _assert_failure(
        client, "nopeSuchMethod", status=404, code=0, message="Unknown OpenSubsonic API call"
    )


async def test_unimplemented_exemplars_404_code0(client):
    await _seed(client)
    for method in ("jukeboxControl", "getPodcasts", "createUser", "getLyrics"):
        _assert_failure(client, method, status=404, code=0, message="Unknown OpenSubsonic API call")


async def test_start_scan_stub_is_200_code0(client):
    await _seed(client)
    _assert_failure(client, "startScan", status=200, code=0)


async def test_get_avatar_stub_is_200_code70(client):
    await _seed(client)
    _assert_failure(client, "getAvatar", status=200, code=70)


async def test_unauthenticated_unknown_method_gets_auth_error(client):
    """R3: an unauthenticated unknown-method request gets the auth error (40),
    not the 404 — auth check precedes dispatch."""
    await _seed(client)
    _ok_body(client)  # control
    response = client.get(
        "/rest/nopeSuchMethod", params={"u": USERNAME, "v": "1.16.1", "c": "test"}
    )
    body = _body(response)
    assert body["status"] == "failed"
    assert body["error"]["code"] == 40


# --- catch-all exhaustiveness (D1: no /rest/* escapes the envelope) -----------


def _assert_envelope_404(response):
    """The unknown-method 404 must be the subsonic envelope, never FastAPI's
    {"detail": ...} nor the static mount."""
    assert response.status_code == 404, response.status_code
    assert response.headers["content-type"].startswith("application/json")
    body = response.json()["subsonic-response"]  # absent -> sonduit JSON error model
    assert body["status"] == "failed"
    assert body["error"]["code"] == 0
    assert body["error"]["message"] == "Unknown OpenSubsonic API call"
    return body


async def test_multi_segment_path_gets_envelope_404(client):
    """D1: /rest/a/b reaches the handler-miss branch, not FastAPI's 404 JSON."""
    await _seed(client)
    _ok_body(client)  # two-claim control
    _assert_envelope_404(client.get("/rest/a/b", params=auth_params()))


async def test_multi_segment_prefixed_path_gets_envelope_404(client):
    await _seed(client)
    _ok_body(client)  # control
    body = _assert_envelope_404(
        client.get("/api/sonduit/rest/a/b", params=auth_params(), headers=INGRESS)
    )
    assert body["serverUrl"] == "http://testserver/api/sonduit"


async def test_trailing_slash_serves_handler(client):
    """/rest/ping/ is the ping handler (trailing slash stripped), not a 404."""
    await _seed(client)
    body = _ok_body(client, "/rest/ping/")
    assert body["status"] == "ok"


async def test_bare_rest_gets_envelope_not_static_404(client):
    """D1: bare /rest answers the envelope, not the static-mount 404."""
    await _seed(client)
    _ok_body(client)  # control
    _assert_envelope_404(client.get("/rest", params=auth_params()))


async def test_unauthenticated_multi_segment_gets_auth_error(client):
    """R3 holds for multi-segment paths too: auth precedes the unknown 404."""
    await _seed(client)
    _ok_body(client)  # control
    response = client.get("/rest/a/b", params={"u": USERNAME, "v": "1.16.1", "c": "test"})
    body = _body(response)
    assert body["status"] == "failed"
    assert body["error"]["code"] == 40


# --- method-axis exhaustiveness (D1: no verb on /rest/* escapes the envelope) --


def _assert_envelope_405(response, verb):
    """A non-GET/POST verb must answer the envelope at 405, never FastAPI's
    {"detail": ...} (405) or the static mount (HEAD -> 404)."""
    assert response.status_code == 405, (verb, response.status_code)
    assert response.headers["content-type"].startswith("application/json"), (
        verb,
        response.headers["content-type"],
    )
    body = response.json()["subsonic-response"]  # {"detail": ...} -> KeyError
    assert body["status"] == "failed", (verb, body)
    assert body["error"]["code"] == 0, (verb, body["error"])
    return body


async def test_non_get_post_methods_on_catch_all_get_envelope_405(client):
    """G1: PUT/PATCH/DELETE/OPTIONS on /rest/<name> reached FastAPI's JSON
    405; HEAD reached the static-mount 404 — both D1 escapes."""
    await _seed(client)
    _ok_body(client)  # two-claim control
    for verb in ("put", "patch", "delete", "options"):
        _assert_envelope_405(getattr(client, verb)("/rest/ping", params=auth_params()), verb)
    head = client.head("/rest/ping", params=auth_params())
    assert head.status_code == 405, head.status_code
    assert head.headers["content-type"].startswith("application/json")
    # httpx discards HEAD bodies (RFC 9110): pin the envelope by pinning its
    # byte-length to the identical PUT answer for the same request.
    put = client.put("/rest/ping", params=auth_params())
    assert head.headers["content-length"] == str(len(put.content))


async def test_non_get_post_methods_on_bare_rest_get_envelope_405(client):
    """The bare ``/rest`` shape has its own route pair; its fallbacks must
    answer the envelope at 405 too."""
    await _seed(client)
    _ok_body(client)  # control
    for verb in ("put", "patch", "delete", "options"):
        _assert_envelope_405(getattr(client, verb)("/rest", params=auth_params()), verb)
    head = client.head("/rest", params=auth_params())
    assert head.status_code == 405, head.status_code
    assert head.headers["content-type"].startswith("application/json")
    put = client.put("/rest", params=auth_params())
    assert head.headers["content-length"] == str(len(put.content))
