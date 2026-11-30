from fastapi.testclient import TestClient


def test_token_lifecycle(client, admin):
    r = client.post("/api/tokens", json={"name": "Hausautomation"})
    assert r.status_code == 200, r.text
    tok = r.json()
    assert tok["token"].startswith("plf_")

    # ohne Cookie und ohne CSRF-Header, nur mit Schlüssel
    bare = TestClient(client.app)
    auth = {"Authorization": f"Bearer {tok['token']}"}
    assert bare.get("/api/printers", headers=auth).status_code == 200
    assert bare.get("/api/printers").status_code == 401
    assert bare.get("/api/printers", headers={"Authorization": "Bearer plf_falsch"}).status_code == 401
    # schreibend geht mit Schlüssel auch ohne CSRF-Header, ohne Schlüssel nicht
    assert bare.post("/api/push/unsubscribe", json={"endpoint": "x"}, headers=auth).status_code == 200
    assert bare.post("/api/push/unsubscribe", json={"endpoint": "x"}).status_code == 403

    listed = client.get("/api/tokens").json()["tokens"]
    assert [t["name"] for t in listed] == ["Hausautomation"]
    assert "token" not in listed[0]

    assert client.delete(f"/api/tokens/{tok['id']}").status_code == 200
    assert bare.get("/api/printers", headers=auth).status_code == 401


def test_bearer_wins_over_cookie(client, admin):
    # Mit Bearer-Header zählt nur der Schlüssel, nicht das Sitzungs-Cookie
    r = client.get("/api/printers", headers={"Authorization": "Bearer plf_falsch"})
    assert r.status_code == 401
