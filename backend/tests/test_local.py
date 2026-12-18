"""Local mode of the desktop app: sign-in with the key, 127.0.0.1 only."""

from fastapi.testclient import TestClient


def _local(client, monkeypatch, key="k" * 40):
    from app import config

    monkeypatch.setattr(config, "LOCAL_KEY", key)
    return TestClient(
        client.app,
        base_url="http://127.0.0.1:38321",
        client=("127.0.0.1", 50000),
        headers={"X-Plateful": "1"},
        follow_redirects=False,
    )


def test_local_login_creates_admin(client, monkeypatch):
    c = _local(client, monkeypatch)
    assert c.get("/api/auth/local", params={"key": "falsch"}).status_code == 404
    r = c.get("/api/auth/local", params={"key": "k" * 40, "app": "tauri://localhost"})
    assert r.status_code == 303
    assert r.headers["location"] == "/?platefulApp=tauri%3A%2F%2Flocalhost#/"
    me = c.get("/api/auth/state").json()
    assert me["user"]["username"] == "lokal" and me["user"]["role"] == "admin"
    assert not me["setup_needed"]
    # second time: the same admin, no new one; a foreign app address is not taken over
    r = c.get("/api/auth/local", params={"key": "k" * 40, "app": "https://evil.example"})
    assert r.headers["location"] == "/#/"
    r = c.get("/api/auth/local", params={"key": "k" * 40, "to": "#/print?link=x"})
    assert r.headers["location"] == "/#/print?link=x"
    assert c.get("/api/auth/state").json()["user"]["id"] == me["user"]["id"]


def test_local_rejects_foreign_host(client, monkeypatch):
    _local(client, monkeypatch)
    evil = TestClient(client.app, base_url="http://evil.example", client=("127.0.0.1", 50000))
    assert evil.get("/api/health").status_code == 421


def test_local_off_without_key(client):
    # without a key (server mode) the route doesn't exist
    assert client.get("/api/auth/local", params={"key": ""}).status_code == 404
