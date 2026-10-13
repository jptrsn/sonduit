"""Database file location resolution (invariant 15)."""

from pathlib import Path

from app.db.database import resolve_db_path


def test_data_dir_env_wins(monkeypatch, tmp_path):
    monkeypatch.setenv("SONDUIT_DATA_DIR", str(tmp_path))
    assert resolve_db_path() == tmp_path / "sonduit.db"


def test_falls_back_to_data_dir_or_cwd(monkeypatch, tmp_path):
    monkeypatch.delenv("SONDUIT_DATA_DIR", raising=False)
    if Path("/data").is_dir():
        # Container shape: the HA mount wins.
        assert resolve_db_path() == Path("/data") / "sonduit.db"
    else:
        # Dev-host shape: data/ relative to the CWD (monkeypatched to tmp).
        monkeypatch.chdir(tmp_path)
        assert resolve_db_path() == Path("data") / "sonduit.db"
