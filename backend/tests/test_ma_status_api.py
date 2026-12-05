"""``GET /api/ma/status`` — the MA connection truth (app-distribution U04).

Every test cites the invariant or completion criterion it guards. The route's
whole contract is "report what the environment says, without asking MA"
(unit-04 frozen contract), so the assertions are about where the four values
come from and about what the route must NOT do:

* **the frozen shape** — the keys the contract names, typed, behind a
  ``response_model`` (criterion 1), at the bare path and under ``X-Ingress-Path``
  (invariants 10/14, the ``test_health.py`` pattern). U05 added ``needs_reauth``
  and made the reserved ``"signin"`` reachable, so this file's key pins are FIVE
  keys — U05's tests are the declared change, and the published-schema pin below
  is what forces that declaration.
* **the two token arms** — a non-blank ``MA_ACCESS_TOKEN`` post-bridge is
  ``token_present: true`` / ``token_source: "option"``; blank, whitespace-only or
  absent is ``false`` / ``"none"`` (criterion 2). The bridge is invariant 20's:
  it exports option values under their own names, so the env IS the post-bridge
  view.
* **the effective config** — ``base_url``/``stream_base_url`` are what
  :class:`app.ma.config.MAConfig` resolves from the environment, including the
  port+2 stream derivation and the honest ``null`` when it cannot derive (criterion 1).
* **no MA call** — an unreachable ``MA_BASE_URL`` still answers 200 and the
  injected MockMA records zero commands, because the route imports nothing from
  the MA client at all (criterion 1 + NFR-1: it must answer when MA is down).
* **the emission pin** — the set of ``token_source`` values reachable from the
  token arms this file drives is exactly ``{"option", "none"}``; the stored
  sign-in credential's ``"signin"`` arm (U05) is pinned in
  ``tests/test_ma_credentials.py``, so the two files together cover the frozen
  three-member set without either hard-coding the other's arms (criterion 2).
"""

import ast
import inspect
import json
import typing
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

import app.api.ma_status as ma_status_module
from app.api.ma_status import MaStatusOut, ma_status_route
from app.ma.config import (
    BASE_URL_ENV,
    DEFAULT_BASE_URL,
    STREAM_BASE_URL_ENV,
    TOKEN_ENV,
)
from app.main import create_app
from tests.ma_fixtures import MockMA

STATUS = "/api/ma/status"
INGRESS = {"X-Ingress-Path": "/api/sonduit"}

# An address no MA can be listening on: port 1 on loopback answers
# connection-refused (or nothing) rather than a fixture response, so a 200 with
# this base_url proves the route never dialled it.
UNREACHABLE = "http://127.0.0.1:1"


@pytest.fixture()
def ma_app(tmp_path, monkeypatch):
    """App on its own MockMA with the MA env scrubbed to the hermetic default.

    The route reads the environment at request time, so each test sets exactly
    the variables it claims about; scrubbing here keeps a value exported on the
    dev host from silently flipping an arm (the ``_ha_env_scrubbed`` leak class,
    review PR 8 F1).
    """
    for name in (BASE_URL_ENV, TOKEN_ENV, STREAM_BASE_URL_ENV):
        monkeypatch.delenv(name, raising=False)
    mock = MockMA()
    app = create_app(db_path=tmp_path / "sonduit.db", ma_client=mock.client())
    with TestClient(app) as test_client:
        mock.requests.clear()
        yield test_client, mock


def _get(client, headers: dict[str, str] | None = None):
    return client.get(STATUS, headers=headers or {})


def _literal_members(annotation) -> tuple:
    """The members of a ``Literal`` (unwrapping an ``Optional`` wrapper if present)."""
    for candidate in (annotation, *typing.get_args(annotation)):
        if typing.get_origin(candidate) is typing.Literal:
            return typing.get_args(candidate)
    return ()


def _handler_body_source() -> str:
    """The route's code with comments and its docstring removed.

    The frozen schema legitimately names all three ``token_source`` members, and
    the module's prose names the reserved value to explain why it is unreachable;
    the emission pin is about the executable arm, so it reads the AST-unparsed
    body rather than the file's text.
    """
    tree = ast.parse(inspect.getsource(ma_status_route))
    function = tree.body[0]
    assert isinstance(function, ast.FunctionDef | ast.AsyncFunctionDef)
    if function.body and isinstance(function.body[0], ast.Expr):
        function.body = function.body[1:]
    return ast.unparse(function)


# ------------------------------------------------------------------ frozen shape


def test_status_returns_exactly_the_frozen_keys(ma_app):
    """Criterion 1: the response is the frozen object — no token value, no undeclared
    field, and the field set is asserted as a set so an extra key fails.

    ``needs_reauth`` is U05's addition; the pre-U05 four-key set is the wrong pin
    now, and the published-schema test below is what makes adding a sixth field a
    deliberate act rather than a silent one."""
    client, _ = ma_app
    response = _get(client)
    assert response.status_code == 200
    body = response.json()
    assert set(body) == {
        "token_present",
        "token_source",
        "base_url",
        "stream_base_url",
        "needs_reauth",
    }
    assert isinstance(body["needs_reauth"], bool)
    assert isinstance(body["token_present"], bool)
    assert isinstance(body["base_url"], str)
    assert body["stream_base_url"] is None or isinstance(body["stream_base_url"], str)


def test_status_schema_declares_the_frozen_response_model():
    """Criterion 1's other half: the shape is enforced by a ``response_model``, and its
    ``token_source`` Literal already carries the reserved ``"signin"`` — that is what
    makes U05 a branch rather than a wire-shape change."""
    fields = MaStatusOut.model_fields
    assert set(fields) == {
        "token_present",
        "token_source",
        "base_url",
        "stream_base_url",
        "needs_reauth",
    }
    assert set(_literal_members(fields["token_source"].annotation)) == {"option", "signin", "none"}
    assert inspect.signature(ma_status_route).return_annotation is MaStatusOut


def test_the_published_openapi_schema_is_the_frozen_fields(ma_app):
    """Criterion 1's third half: the shape FastAPI *publishes* for this route.

    The body pin and the model pin above both read what the handler happens to
    serialize, so a field that is declared but excluded from the dump slips past
    them. This reads the contract instead: the ``$ref`` under the route's own
    ``200`` response, resolved against ``components.schemas``. It is also the only
    pin that sees the schema a client generator or U05's SPA would consume.
    """
    client, _ = ma_app
    schema = client.app.openapi()
    ref = schema["paths"][STATUS]["get"]["responses"]["200"]["content"]["application/json"][
        "schema"
    ]["$ref"]
    name = ref.rsplit("/", 1)[-1]
    assert name == "MaStatusOut", f"the route must publish its own model, got {name}"
    definition = schema["components"]["schemas"][name]
    assert set(definition["properties"]) == {
        "token_present",
        "token_source",
        "base_url",
        "stream_base_url",
        "needs_reauth",
    }
    # ``needs_reauth`` is optional in the schema because it has a default — the
    # deliberate choice that lets U05 add it without a required-field migration
    # for a client that has not been updated.
    assert sorted(definition["required"]) == ["base_url", "token_present", "token_source"]
    assert definition["properties"]["needs_reauth"]["type"] == "boolean"


def test_the_model_forbids_a_field_no_one_declared():
    """The freeze has to bind construction, not just serialization.

    Pydantic's default silently drops an unexpected keyword, so a U05 edit that
    passes a fifth value to ``MaStatusOut(...)`` would look identical on the wire
    while the code claimed otherwise. ``extra="forbid"`` makes that a hard error;
    this pins the config is still there and that it actually bites.
    """
    assert MaStatusOut.model_config.get("extra") == "forbid"
    with pytest.raises(ValidationError, match="stream_port"):
        MaStatusOut(
            token_present=False,
            token_source="none",
            base_url="http://homeassistant:2291",
            stream_base_url=None,
            needs_reauth=False,
            stream_port=8095,
        )


# ------------------------------------------------------------------- token arms


def test_non_blank_token_reports_option(ma_app, monkeypatch):
    """Criterion 2: the option arm. A token exported by the invariant-20 bridge is
    a non-blank env value, and that is the ONLY thing this route consults."""
    client, _ = ma_app
    monkeypatch.setenv(TOKEN_ENV, "long-lived-token-value")
    assert _get(client).json() == {
        "token_present": True,
        "token_source": "option",
        "base_url": DEFAULT_BASE_URL,
        "stream_base_url": "http://homeassistant:2293",
        # U05: an option-managed token is never the arm a Connect button fixes.
        "needs_reauth": False,
    }


@pytest.mark.parametrize("value", ["", "   ", "\t\n"])
def test_blank_token_reports_none(ma_app, monkeypatch, value):
    """Criterion 2: blank/whitespace is no token (the same blank-means-absent rule
    the options bridge applies before exporting, invariant 20)."""
    client, _ = ma_app
    monkeypatch.setenv(TOKEN_ENV, value)
    body = _get(client).json()
    assert body["token_present"] is False
    assert body["token_source"] == "none"


def test_absent_token_reports_none(ma_app):
    """Criterion 2's third arm: the variable absent from the environment at all."""
    client, _ = ma_app
    body = _get(client).json()
    assert body["token_present"] is False
    assert body["token_source"] == "none"


def test_token_value_never_leaves_the_route(ma_app, monkeypatch):
    """The token is a secret: the response carries presence and source only. The
    documented value must not appear anywhere in the body (invariant 18's Bearer
    secret; the names-only logging precedent in app/ha_options.py)."""
    client, _ = ma_app
    secret = "super-secret-long-lived-token"
    monkeypatch.setenv(TOKEN_ENV, secret)
    body = _get(client).content.decode()
    assert secret not in body
    assert json.loads(body)["token_present"] is True


# -------------------------------------------------------------- effective config


def test_base_url_is_the_effective_config_value(ma_app, monkeypatch):
    """Criterion 1: ``base_url`` is what MAConfig resolves — stripped and
    trailing-slash-normalized — not the raw env string."""
    client, _ = ma_app
    monkeypatch.setenv(BASE_URL_ENV, "  http://ma.lan:8095//  ")
    assert _get(client).json()["base_url"] == "http://ma.lan:8095"


@pytest.mark.parametrize("value", ["", "   "])
def test_blank_base_url_degrades_to_the_documented_default(ma_app, monkeypatch, value):
    """MAConfig's own degradation (invariant 18's default), reported honestly rather
    than as an empty string."""
    client, _ = ma_app
    monkeypatch.setenv(BASE_URL_ENV, value)
    assert _get(client).json()["base_url"] == DEFAULT_BASE_URL


def test_stream_base_url_is_the_explicit_option(ma_app, monkeypatch):
    """The U01 option is surfaced verbatim (normalized) — this is the value the
    config.yaml comment names U04 as the first reader of."""
    client, _ = ma_app
    monkeypatch.setenv(STREAM_BASE_URL_ENV, "http://192.168.1.10:9000/")
    assert _get(client).json()["stream_base_url"] == "http://192.168.1.10:9000"


def test_stream_base_url_is_derived_when_unset(ma_app, monkeypatch):
    """Invariant 18: unset ⇒ MA_BASE_URL with the port +2 (MA's stream-server
    default), computed by MAConfig rather than restated here."""
    client, _ = ma_app
    monkeypatch.setenv(BASE_URL_ENV, "http://homeassistant:2291")
    monkeypatch.delenv(STREAM_BASE_URL_ENV, raising=False)
    assert _get(client).json()["stream_base_url"] == "http://homeassistant:2293"


def test_stream_base_url_is_null_when_it_cannot_be_derived(ma_app, monkeypatch):
    """The honest null (invariant 36's discipline): a portless base URL has no
    derivable stream port, and an empty option is not a URL either."""
    client, _ = ma_app
    monkeypatch.setenv(BASE_URL_ENV, "http://homeassistant")
    monkeypatch.setenv(STREAM_BASE_URL_ENV, "")
    assert _get(client).json()["stream_base_url"] is None


# ------------------------------------------------------------------ no MA call


def test_unreachable_base_url_still_answers_200(ma_app, monkeypatch):
    """Criterion 1: the route must answer when MA is down — a refused connection at
    ``MA_BASE_URL`` changes nothing about the answer."""
    client, mock = ma_app
    monkeypatch.setenv(BASE_URL_ENV, UNREACHABLE)
    monkeypatch.setenv(TOKEN_ENV, "some-token")
    response = _get(client)
    assert response.status_code == 200
    assert response.json()["base_url"] == UNREACHABLE
    assert mock.requests == []


def test_status_touches_nothing_from_the_ma_client(ma_app):
    """Criterion 1 / invariant 8: no MA command is issued on this path — the
    injected MockMA records zero requests across both token arms."""
    client, mock = ma_app
    _get(client)
    assert mock.requests == []
    # The structural half: the module behind this route imports neither the MA
    # client nor httpx, so an MA round trip can only arrive as a visible edit
    # (which would also break the requests pin above).
    module_source = Path(inspect.getfile(ma_status_module)).read_text(encoding="utf-8")
    imported = sorted(
        {
            node.module or ""
            for node in ast.walk(ast.parse(module_source))
            if isinstance(node, (ast.Import, ast.ImportFrom))
        }
        | {
            alias.name
            for node in ast.walk(ast.parse(module_source))
            if isinstance(node, ast.Import)
            for alias in node.names
        }
    )
    forbidden = [name for name in imported if name.startswith(("app.ma.client", "httpx"))]
    assert not forbidden, f"{forbidden} would put an MA call on the status path"


async def test_no_outbound_request_leaves_the_process_while_the_route_runs(ma_app, monkeypatch):
    """The MA-free property's behavioural half — and the one that catches a call
    smuggled in through a helper rather than an import.

    The MockMA counter only sees traffic that reaches the injected client; an
    ``httpx.AsyncClient`` constructed inside a helper would bypass it, and the AST
    scan only reads this module's own imports. So watch the transport layer
    itself: every ``httpx.AsyncClient.request`` issued while the route runs is
    recorded. The TestClient rides the ASGI transport (a sync ``httpx.Client``),
    so nothing about serving the request itself shows up here.

    The negative result is only meaningful if the net can catch something, so the
    test also dials a real async request and asserts the recorder saw it
    (.agent/verification-protocol.md: "a negative result is a claim about the
    feature and the harness").
    """
    client, mock = ma_app
    seen: list[str] = []
    original = httpx.AsyncClient.request

    async def recording_request(self, method, url, *args, **kwargs):  # type: ignore[no-untyped-def]
        seen.append(f"{method} {url}")
        return await original(self, method, url, *args, **kwargs)

    monkeypatch.setattr(httpx.AsyncClient, "request", recording_request)

    response = _get(client)
    assert response.status_code == 200
    assert seen == [], f"the status route issued outbound requests: {seen}"
    assert mock.requests == []

    # Harness sanity: the same net does catch a request that really happens.
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda r: httpx.Response(200))
    ) as probe:
        await probe.get("http://homeassistant:2291/api")
    assert any("homeassistant:2291" in call for call in seen), (
        "the tripwire cannot see outbound requests, so the assertion above proves nothing"
    )


# ------------------------------------------------------------------ ingress duality


def test_status_is_served_under_the_ingress_prefix(client):
    """Invariants 10/14: the same JSON at the bare path and under X-Ingress-Path
    (the pattern test_health.py already uses)."""
    bare = _get(client).json()
    prefixed = _get(client, headers=INGRESS)
    assert prefixed.status_code == 200
    assert prefixed.json() == bare


# ---------------------------------------------------------------- emission pin


def test_token_source_emission_set_is_option_and_none_only(ma_app, monkeypatch):
    """Criterion 2's pin test: across every arm this unit can reach, the emitted
    ``token_source`` set is exactly {"option", "none"}.

    U05 activates the reserved "signin" from the stored credential and amends this
    pin; until then the literal must not be producible by this route at all — the
    handler's own source (not the schema, which freezes all three values) is
    asserted free of it, so restoring an emit here goes red.
    """
    client, _ = ma_app
    emitted: set[str] = set()
    for value in ("present-token", "", "   "):
        monkeypatch.setenv(TOKEN_ENV, value)
        emitted.add(_get(client).json()["token_source"])
    monkeypatch.delenv(TOKEN_ENV, raising=False)
    emitted.add(_get(client).json()["token_source"])
    assert emitted == {"option", "none"}

    handler_source = _handler_body_source()
    assert "signin" not in handler_source, (
        "this unit must not emit the value U05 reserves for the stored credential"
    )
