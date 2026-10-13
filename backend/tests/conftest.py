import pytest
from fastapi.testclient import TestClient

from app.db.database import Database
from app.main import create_app


@pytest.fixture()
def client(tmp_path) -> TestClient:
    """TestClient with lifespan: startup opens and migrates a temp-file DB."""
    app = create_app(db_path=tmp_path / "sonduit.db")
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
