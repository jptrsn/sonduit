import pytest
from fastapi.testclient import TestClient

from app.db.database import Database
from app.main import create_app
from tests.ma_fixtures import MockMA

_HA_ENV_VARS = (
    "HA_WS_URL",
    "HA_BASE_URL",
    "SUPERVISOR_TOKEN",
    "HA_ACCESS_TOKEN",
    "SONDUIT_HA_PLAYBACK_EVENTS",
    "SONDUIT_MA_PLAYLIST_MIRROR",
)

_STATIC_ENV_VARS = ("SONDUIT_STATIC_DIR",)

_SUBSONIC_ENV_VARS = ("SUBSONIC_USERNAME", "SUBSONIC_PASSWORD", "SUBSONIC_API_KEYS")

_INGRESS_ENV_VARS = ("SONDUIT_INGRESS_ALLOWLIST",)

_SYNC_ENV_VARS = ("SONDUIT_MA_LOCAL_PATH", "SONDUIT_SYNC_MEDIA_PATH")


@pytest.fixture(autouse=True)
def _ingress_env_scrubbed(monkeypatch):
    """Hermeticity (B1 gate): create_app resolves SONDUIT_INGRESS_ALLOWLIST
    at factory time, so a value exported on the dev host would silently
    403 every non-loopback test peer."""
    for name in _INGRESS_ENV_VARS:
        monkeypatch.delenv(name, raising=False)


@pytest.fixture(autouse=True)
def _ha_env_scrubbed(monkeypatch):
    """Keep the suite hermetic (review PR 8, F1): create_app resolves
    HAConfig.from_env() whenever ha_config is not injected, so a token
    exported on the host would silently enable the telemetry loop and
    spawn a listener dialing a real WS URL in the background. Tests that
    need a specific value monkeypatch it in the test body, after this
    fixture runs."""
    for name in _HA_ENV_VARS:
        monkeypatch.delenv(name, raising=False)


@pytest.fixture(autouse=True)
def _static_env_scrubbed(monkeypatch):
    """Keep the suite hermetic (unit-02 report finding): resolve_static_dir()
    reads SONDUIT_STATIC_DIR (intent D2), so a value exported on the dev host
    would silently point every client-fixture static test at that dir instead
    of the committed placeholder — the same leak class _ha_env_scrubbed closes
    (review PR 8, F1). Autouse fixtures run before the client fixture that
    builds the app; tests that need a value monkeypatch it in the test body,
    after this fixture runs. Pinned by
    test_spa_serving.py::test_host_exported_static_dir_cannot_break_the_panel."""
    for name in _STATIC_ENV_VARS:
        monkeypatch.delenv(name, raising=False)


@pytest.fixture(autouse=True)
def _subsonic_env_scrubbed(monkeypatch):
    """Keep the suite hermetic (review PR 24, F3): the lifespan credential
    bootstrap (create_app, D2/R6) reads SUBSONIC_USERNAME/PASSWORD/API_KEYS,
    so a credential exported on the dev host would silently seed a row into
    every client-fixture DB — the same leak class _ha_env_scrubbed closes
    (review PR 8, F1). Tests that need a value (the env-bootstrap tests)
    delenv/setenv in the test body via _env, after this fixture runs."""
    for name in _SUBSONIC_ENV_VARS:
        monkeypatch.delenv(name, raising=False)


@pytest.fixture(autouse=True)
def _sync_env_scrubbed(monkeypatch):
    """Keep the suite hermetic (leak-class pattern, review PR 8 F1): media
    reads SONDUIT_MA_LOCAL_PATH (intent-8 fact 7, B3 amendment) AT CALL
    TIME, so a scan root exported on the dev host would silently flip
    every eligibility arm from the honest 0 to a redirect — the assertion
    that a fixture "answers the honest error 0" would be a lie.
    SONDUIT_SYNC_MEDIA_PATH (U4/D4) joins the scrub for the same reason and
    is read EARLIER still — once per app by create_app — so a host-exported
    media dir would silently put every TestClient into mapped-disk mode and
    make the unmapped-shape pins (no size/sha256/selected, max_bytes ⇒ 400
    budget_unsupported) claims about a mode the test never chose. Tests that
    need a value monkeypatch it in the test body, after this fixture
    runs."""
    for name in _SYNC_ENV_VARS:
        monkeypatch.delenv(name, raising=False)


@pytest.fixture()
def client(tmp_path) -> TestClient:
    """TestClient with lifespan: startup opens and migrates a temp-file DB.

    A mocked MA client is the default (no live services, AGENTS.md); the
    startup provider-scope reconcile (unit 04) runs against it.
    """
    app = create_app(db_path=tmp_path / "sonduit.db", ma_client=MockMA().client())
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture()
async def db(tmp_path):
    """A migrated, temp-file database for repository tests."""
    database = Database(tmp_path / "test.db")
    await database.open()
    await database.migrate()
    yield database
    await database.close()
