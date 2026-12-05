"""``docs/ma-auth.md`` — the grounded docs are pinned to the code and to their sources.

The unit's purpose is that this question never re-opens in a support thread, which
only holds while the page stays true. Three halves, in the repo's docs-pin shape
(``tests/test_stats_docs.py`` for the byte-exact samples, ``tests/test_sync_journey.py``
for the absence pins):

* **the samples** — the two ``GET /api/ma/status`` bodies the page prints are
  re-emitted from the real route (token set / token empty) and must appear
  verbatim, so the docs cannot drift from the frozen four-field response.
* **the sources** — every fact the page leans on is cited with the file it came
  from (MA 2.10.13, Supervisor 2026.11.0, HA Core 2026.11.3, the client
  1.8.1 helper, the music-assistant.io API page) and the page must state the
  conclusion the intent ratified: an app needs a token, because the
  HA-integration no-login is the Supervisor handoff and is not available to
  apps. A rewrite that drops a citation, or softens the conclusion to
  "usually not needed", fails here.
* **the pointers** — ``docs/ha-bridge.md``'s ``ma_error`` troubleshooting row
  points at this page (the criterion), and the SPA's docs link names it (the
  runtime image ships only ``backend/`` + the built SPA, so the link target is
  the developer's choice — and therefore pinned rather than assumed).
"""

import json
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.ma.config import BASE_URL_ENV, STREAM_BASE_URL_ENV, TOKEN_ENV
from app.main import create_app
from tests.ma_fixtures import MockMA

REPO_ROOT = Path(__file__).resolve().parents[2]
DOCS = REPO_ROOT / "docs" / "ma-auth.md"
HA_BRIDGE_DOCS = REPO_ROOT / "docs" / "ha-bridge.md"
SPA_ALERT = REPO_ROOT / "frontend" / "src" / "components" / "MaConnectAlert.tsx"

STATUS = "/api/ma/status"

# The intent's citations, as the page must print them. Each entry is
# (label, needles that must all appear) — version-pinned file citations, so a
# bare "the MA docs" cannot satisfy it.
_SOURCES: list[tuple[str, tuple[str, ...]]] = [
    (
        "F1 — MA announces to the Supervisor with a token",
        (
            "2.10.13",
            "controllers/discovery/controller.py",
            "_announce_to_homeassistant",
            "supervisor/discovery",
            "HA_ANNOUNCE_INTERVAL",
            "INGRESS_SERVER_PORT",
        ),
    ),
    (
        "F2 — the discovery read is HA-Core-only",
        (
            "2026.11.0",
            "supervisor/api/discovery.py",
            "require_home_assistant",
            "supervisor/api/utils.py",
            "HTTPUnauthorized",
        ),
    ),
    (
        "F3 — the token never leaves HA Core",
        (
            "2026.11.3",
            "as_json_fragment",
            "config_entries.py",
            "components/music_assistant/config_flow.py",
        ),
    ),
    (
        "F4 — the token is ingress-site-bound",
        (
            "auth_middleware.py",
            "get_authenticated_user",
            "authenticate_with_token",
            "is_request_from_ingress",
            "HASSIO_SUPERVISOR_IP",
            "172.30.32.2",
        ),
    ),
    (
        "F5 — MA documents the token requirement",
        ("music-assistant.io", "Settings → Profile", "Long-lived access token"),
    ),
    (
        "F6 — the self-service flow is MA's own login",
        (
            "1.8.1",
            "auth_helpers.py",
            "create_long_lived_token",
            "auth/token/create",
            "return_url",
            "device_name",
        ),
    ),
]

# The claims the page must make, beyond the citations: the ratified conclusion
# and both provisioning paths. Phrased as the page phrases them, checked as
# substrings so surrounding prose can improve without breaking the pin.
_CLAIMS = (
    "Apps need a token",
    "not available to apps",
    "MA_ACCESS_TOKEN",
    "Long-lived access token",
    "Connect to Music Assistant",
    "auth/token/create",
    "options.json",
    "token_source",
    "token_present",
    "stream_base_url",
    "GET /api/ma/status HTTP/1.1",
)


@pytest.fixture(scope="module")
def doc_text() -> str:
    assert DOCS.exists(), f"{DOCS} is missing — the docs are part of this unit's contract"
    return DOCS.read_text(encoding="utf-8")


@pytest.fixture()
def status_client(tmp_path, monkeypatch):
    """The real app with the MA env at its documented defaults (hermetic) — the
    exact state the docs' token-empty sample describes."""
    for name in (BASE_URL_ENV, TOKEN_ENV, STREAM_BASE_URL_ENV):
        monkeypatch.delenv(name, raising=False)
    app = create_app(db_path=tmp_path / "sonduit.db", ma_client=MockMA().client())
    with TestClient(app) as test_client:
        yield test_client, monkeypatch


def _body(client: TestClient, monkeypatch, *, token: str | None) -> str:
    """The route's body, pretty-printed the way the docs print it."""
    if token is None:
        monkeypatch.delenv(TOKEN_ENV, raising=False)
    else:
        monkeypatch.setenv(TOKEN_ENV, token)
    response = client.get(STATUS)
    assert response.status_code == 200, response.text
    return json.dumps(json.loads(response.content), indent=2, ensure_ascii=False)


# ------------------------------------------------------------------ the samples


def test_the_documented_status_bodies_are_byte_exact(status_client, doc_text):
    """Both printed samples are what the route actually returns — no token arm and
    token arm. A field renamed, reordered, or gained anywhere makes the docs wrong,
    not the test nit."""
    client, monkeypatch = status_client
    drifted = [
        label
        for label, token in (("token_source none", None), ("token_source option", "doc-token"))
        if _body(client, monkeypatch, token=token) not in doc_text
    ]
    assert not drifted, "documented sample(s) no longer match GET /api/ma/status: " + "; ".join(
        drifted
    )


def test_the_docs_print_a_reproducible_request_line(status_client, doc_text):
    """The sample is only a sample if a reader can reproduce it: the request line is
    present and the printed bodies are JSON objects."""
    client, monkeypatch = status_client
    assert "GET /api/ma/status HTTP/1.1" in doc_text
    assert _body(client, monkeypatch, token=None).startswith("{")


def test_the_status_route_never_echoes_the_documented_token(status_client, doc_text):
    """The page promises the token value is never in the response. Asserted on the
    route (the docs' claim), not on the docs: a real token string stays out."""
    client, monkeypatch = status_client
    _body(client, monkeypatch, token="doc-token-value-that-must-not-leak")
    response = client.get(STATUS)
    assert "doc-token" not in response.content.decode()
    assert "token" in doc_text  # the page is about tokens; the value is not


# --------------------------------------------------------------------- sources


@pytest.mark.parametrize(("label", "needles"), _SOURCES, ids=[label for label, _ in _SOURCES])
def test_every_cited_fact_names_its_primary_source(doc_text, label, needles):
    """Each of F1-F6 must carry its version-pinned source. The page's whole value is
    "verified with sources"; a fact restated without its citation is unverifiable
    prose and this unit's reason for existing."""
    missing = [needle for needle in needles if needle not in doc_text]
    assert not missing, f"{label}: missing citation element(s) {missing} in {DOCS.name}"


def test_the_page_states_the_ratified_conclusion_and_both_paths(doc_text):
    """The conclusion (intent F1-F5 / D3) and the two ways to provide a token. These
    are the sentences a support thread will be pointed at, so they are pinned rather
    than paraphrase-fragile."""
    missing = [claim for claim in _CLAIMS if claim not in doc_text]
    assert not missing, f"{DOCS.name} is missing: {missing}"


def test_the_page_keeps_its_not_verified_section(doc_text):
    """The tests-only device policy: container/ingress/live-MA checks stay declared
    human work on the page itself, not implied by it."""
    assert "NOT VERIFIED" in doc_text
    for phrase in ("ingress", "manual (human)"):
        assert phrase in doc_text, phrase


# -------------------------------------------------------------------- pointers


def test_the_ha_bridge_ma_error_row_points_here():
    """The criterion: docs/ha-bridge.md's ``ma_error`` troubleshooting row gains a
    pointer to this page. Row-scoped on purpose — a stray mention of the filename
    elsewhere in that file must not satisfy it, and the taxonomy itself (the frozen
    ``error_type`` members) must stay untouched by the pointer."""
    rows = [
        line
        for line in HA_BRIDGE_DOCS.read_text(encoding="utf-8").splitlines()
        if line.startswith("| `ma_error`")
    ]
    assert len(rows) == 1, "the ma_error troubleshooting row must exist exactly once"
    assert "ma-auth.md" in rows[0], rows[0]
    # The row still describes the same member — the pointer did not rename the taxonomy.
    assert rows[0].startswith("| `ma_error`")
    assert "`ma_unreachable`" not in rows[0]


def test_the_spa_alert_links_this_page():
    """The frozen Alert "links docs/ma-auth.md". The runtime image ships only
    ``backend/`` plus ``/app/frontend/dist`` (app/Dockerfile's COPY lines,
    .dockerignore), so the link target is the developer's choice — and therefore
    pinned here: the component the SPA renders must name this file."""
    source = SPA_ALERT.read_text(encoding="utf-8")
    hrefs = re.findall(r"https://[^\"'`\s]+", source)
    assert hrefs, f"{SPA_ALERT.name} must carry an absolute docs URL (the image has no docs/)"
    assert any(href.endswith("docs/ma-auth.md") for href in hrefs), hrefs
    assert "docs/ma-auth.md" in source
