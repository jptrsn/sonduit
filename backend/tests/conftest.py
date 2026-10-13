import pytest
from fastapi.testclient import TestClient

from app.db.database import Database
from app.main import create_app


@pytest.fixture()
def client() -> TestClient:
    return TestClient(create_app())


@pytest.fixture()
async def db(tmp_path):
    """A migrated, temp-file database for repository tests."""
    database = Database(tmp_path / "test.db")
    await database.open()
    await database.migrate()
    yield database
    await database.close()
