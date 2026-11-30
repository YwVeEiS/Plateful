import pytest
from fastapi.testclient import TestClient


@pytest.fixture()
def client(tmp_path, monkeypatch):
    from app import auth, config

    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "plateful.db")
    monkeypatch.setattr(config, "BACKUP_DIR", tmp_path / "backups")
    monkeypatch.setattr(config, "FILES_DIR", tmp_path / "files")
    monkeypatch.setattr(config, "SLICES_DIR", tmp_path / "slices")
    auth.reset_failures()
    from app.main import app

    app.state.testing = True
    with TestClient(app, headers={"X-Plateful": "1"}) as c:
        yield c


def setup_admin(client, username="admin", password="geheim123", **extra):
    r = client.post("/api/auth/setup", json={"username": username, "password": password, **extra})
    assert r.status_code == 200, r.text
    return r.json()["user"]


@pytest.fixture()
def admin(client):
    return setup_admin(client)
