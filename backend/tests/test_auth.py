from fastapi.testclient import TestClient

from .conftest import setup_admin


def test_health(client):
    r = client.get("/api/health")
    assert r.json()["ok"] is True


def test_csrf_header_required(client):
    raw = TestClient(client.app)
    r = raw.post("/api/auth/login", json={"username": "a", "password": "b"})
    assert r.status_code == 403
    assert r.json()["detail"]["code"] == "csrf_header_missing"


def test_setup_flow(client):
    s = client.get("/api/auth/state").json()
    assert s["setup_needed"] is True and s["user"] is None
    user = setup_admin(client, display_name="Alex", instance_name="Werkstatt", language="de", accent="green")
    assert user["is_admin"] and user["display_name"] == "Alex"
    assert user["settings"]["language"] == "de"
    s = client.get("/api/auth/state").json()
    assert s["setup_needed"] is False
    assert s["user"]["username"] == "admin"
    assert {k: s["app"][k] for k in ("instance_name", "default_language", "accent")} == {
        "instance_name": "Werkstatt",
        "default_language": "de",
        "accent": "green",
    }
    # second time doesn't work
    r = client.post("/api/auth/setup", json={"username": "x", "password": "geheim123"})
    assert r.status_code == 409


def test_setup_validates(client):
    r = client.post("/api/auth/setup", json={"username": "a b", "password": "geheim123"})
    assert r.json()["detail"]["code"] == "username_invalid"
    r = client.post("/api/auth/setup", json={"username": "admin", "password": "kurz"})
    assert r.json()["detail"]["code"] == "password_short"


def test_login_logout(client, admin):
    client.post("/api/auth/logout")
    assert client.get("/api/me").status_code == 401
    r = client.post("/api/auth/login", json={"username": "admin", "password": "falsch123"})
    assert r.status_code == 401
    r = client.post("/api/auth/login", json={"username": "ADMIN", "password": "geheim123"})
    assert r.status_code == 200
    assert client.get("/api/me").json()["user"]["username"] == "admin"


def test_invite_register_roles(client, admin):
    code = client.post("/api/admin/invites", json={"note": "Anna", "role": "user"}).json()["code"]
    assert client.get(f"/api/auth/invite/{code}").json()["valid"] is True
    other = TestClient(client.app, headers={"X-Plateful": "1"})
    r = other.post("/api/auth/register", json={"username": "anna", "password": "geheim123", "code": code})
    assert r.status_code == 200, r.text
    assert r.json()["user"]["role"] == "user"
    # invitation is used up
    r = other.post("/api/auth/register", json={"username": "bob", "password": "geheim123", "code": code})
    assert r.json()["detail"]["code"] == "invite_invalid"
    # user may not enter the admin area
    assert other.get("/api/admin/users").status_code == 403
    users = client.get("/api/admin/users").json()
    assert [u["username"] for u in users] == ["admin", "anna"]


def test_settings(client, admin):
    r = client.put("/api/me/settings", json={"settings": {"theme": "dark", "accent": "pink"}})
    s = r.json()["settings"]
    assert s["theme"] == "dark" and s["accent"] == "pink" and s["language"] == "auto"
    # a value outside the choices or an unknown key is refused, nothing is saved
    for bad in ({"language": "xx"}, {"foo": 1}, {"accent": "lila"}):
        assert client.put("/api/me/settings", json={"settings": {"theme": "light", **bad}}).status_code == 422
    assert client.get("/api/me").json()["user"]["settings"]["theme"] == "dark"


def test_settings_precheck(client, admin):
    s = client.get("/api/me").json()["user"]["settings"]
    assert s["precheck"] is True and s["precheck_hidden"] == []
    assert s["expert"] is False
    r = client.put(
        "/api/me/settings",
        json={"settings": {"precheck": False, "precheck_hidden": ["bed:petg:smooth", "bed:petg:smooth", "supports"]}},
    )
    s = r.json()["settings"]
    assert s["precheck"] is False and s["precheck_hidden"] == ["bed:petg:smooth", "supports"]
    # kept on the account, other settings stay
    client.put("/api/me/settings", json={"settings": {"theme": "dark"}})
    s = client.get("/api/me").json()["user"]["settings"]
    assert s["precheck"] is False and s["precheck_hidden"] == ["bed:petg:smooth", "supports"] and s["theme"] == "dark"
    # wrong type or entry is refused
    for bad in (
        {"precheck": "no"},
        {"precheck_hidden": ["ok", 3]},
        {"precheck_hidden": [""]},
        {"precheck_hidden": ["x" * 500]},
    ):
        assert client.put("/api/me/settings", json={"settings": bad}).status_code == 422
    # the list is capped, the newest stay
    r = client.put("/api/me/settings", json={"settings": {"precheck_hidden": [f"n{i}" for i in range(300)]}})
    s = r.json()["settings"]
    assert s["precheck"] is False and len(s["precheck_hidden"]) == 200 and s["precheck_hidden"][-1] == "n299"


def test_admin_app_settings(client, admin):
    r = client.put("/api/admin/settings", json={"instance_name": "  ", "accent": "teal"})
    assert r.json()["instance_name"] == "Plateful" and r.json()["accent"] == "teal"
    assert client.put("/api/admin/settings", json={"accent": "lila"}).status_code == 400


def test_password_reset(client, admin):
    code = client.post("/api/admin/invites", json={}).json()["code"]
    other = TestClient(client.app, headers={"X-Plateful": "1"})
    uid = other.post("/api/auth/register", json={"username": "anna", "password": "geheim123", "code": code}).json()[
        "user"
    ]["id"]
    token = client.post(f"/api/admin/users/{uid}/reset").json()["token"]
    assert other.post("/api/auth/reset", json={"token": token, "password": "neuesPasswort"}).status_code == 200
    assert other.post("/api/auth/login", json={"username": "anna", "password": "neuesPasswort"}).status_code == 200


def test_password_reset_for_own_account(client, admin):
    """An admin who forgot their password creates the link for themselves (More, Users & invites)."""
    token = client.post(f"/api/admin/users/{admin['id']}/reset").json()["token"]
    assert client.post("/api/auth/reset", json={"token": token, "password": "neuesPasswort"}).status_code == 200
    assert client.get("/api/me").status_code == 401  # signed out everywhere, also here
    assert client.post("/api/auth/login", json={"username": "admin", "password": "neuesPasswort"}).status_code == 200


def test_websocket_requires_login(client, admin):
    with client.websocket_connect("/ws") as ws:
        hello = ws.receive_json()
        assert hello["type"] == "hello" and "version" in hello


def test_settings_expert(client, admin):
    r = client.put("/api/me/settings", json={"settings": {"expert": True}})
    assert r.json()["settings"]["expert"] is True
    assert client.put("/api/me/settings", json={"settings": {"expert": "yes"}}).status_code == 422
    assert client.put("/api/me/settings", json={"settings": {"expert": 0}}).status_code == 422
    assert client.get("/api/me").json()["user"]["settings"]["expert"] is True
