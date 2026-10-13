import pytest
from fastapi.testclient import TestClient

from app.db.database import Database
from app.main import create_app
from tests.ma_fixtures import MockMA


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
