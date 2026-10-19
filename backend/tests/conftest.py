import pytest
from fastapi.testclient import TestClient

from app.db.database import Database
from app.main import create_app
from tests.ma_fixtures import MockMA

_HA_ENV_VARS = ("HA_WS_URL", "HA_BASE_URL", "SUPERVISOR_TOKEN", "HA_ACCESS_TOKEN")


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
