from fastapi.testclient import TestClient


def test_token_lifecycle(client, admin):
    r = client.post("/api/tokens", json={"name": "Hausautomation"})
    assert r.status_code == 200, r.text
    tok = r.json()
    assert tok["token"].startswith("plf_")

    # without a cookie and without the CSRF header, only with the token
    bare = TestClient(client.app)
    auth = {"Authorization": f"Bearer {tok['token']}"}
    assert bare.get("/api/printers", headers=auth).status_code == 200
    assert bare.get("/api/printers").status_code == 401
    assert bare.get("/api/printers", headers={"Authorization": "Bearer plf_falsch"}).status_code == 401
    # writing works with a token even without the CSRF header, without a token it doesn't
    assert bare.post("/api/push/unsubscribe", json={"endpoint": "x"}, headers=auth).status_code == 200
    assert bare.post("/api/push/unsubscribe", json={"endpoint": "x"}).status_code == 403

    listed = client.get("/api/tokens").json()["tokens"]
    assert [t["name"] for t in listed] == ["Hausautomation"]
    assert "token" not in listed[0]

    assert client.delete(f"/api/tokens/{tok['id']}").status_code == 200
    assert bare.get("/api/printers", headers=auth).status_code == 401


def test_bearer_wins_over_cookie(client, admin):
    # with a Bearer header only the token counts, not the session cookie
    r = client.get("/api/printers", headers={"Authorization": "Bearer plf_falsch"})
    assert r.status_code == 401
