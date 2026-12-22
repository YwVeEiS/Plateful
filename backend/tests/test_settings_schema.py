"""Account settings schema (settings_schema.py): defaults, strict writing, tolerant reading, web app mirror."""

import json
from pathlib import Path

from app import db
from app.settings_schema import KEYS, defaults, load_settings, schema_export

MIRROR = Path(__file__).resolve().parents[2] / "frontend" / "src" / "lib" / "settings.schema.json"


def test_defaults():
    assert defaults() == {
        "language": "auto",
        "theme": "auto",
        "accent": "",
        "advanced": False,
        "precheck": True,
        "precheck_hidden": [],
        "expert": False,
        "first_layer": False,
    }
    assert tuple(defaults()) == KEYS
    # the list default is not shared between calls
    defaults()["precheck_hidden"].append("x")
    assert defaults()["precheck_hidden"] == []


def test_web_app_mirror_matches():
    """frontend/src/lib/settings.schema.json is what the web app checks its constant against (settings.test.js).
    Regenerate after a change: python -m app.settings_schema > ../frontend/src/lib/settings.schema.json"""
    assert json.loads(MIRROR.read_text()) == schema_export()


def test_schema_export_choices():
    c = schema_export()["choices"]
    assert c["language"] == ["auto", "de", "en"] and c["theme"] == ["auto", "light", "dark"]
    assert c["accent"][0] == "" and "teal" in c["accent"]
    assert set(c) == {"language", "theme", "accent"}


def test_load_tolerates_old_data():
    raw = {
        "theme": "dark",
        "expert": "yes",  # wrong type → default
        "language": "fr",  # no longer a choice → default
        "precheck_hidden": ["a", 3, "", "x" * 500, "a", "b"],  # entries that still fit stay
        "old_switch": True,  # unknown → not shown
        "learn": {"hidden": True},  # other modules' state → not an account setting
    }
    s = load_settings(json.dumps(raw))
    assert s == {**defaults(), "theme": "dark", "precheck_hidden": ["a", "b"]}
    for broken in ("", "not json", "[1, 2]", None, b"{}", 5):
        assert load_settings(broken) == defaults()


def test_put_keeps_other_keys_and_old_rows_load(client, admin):
    conn = db.connect()
    try:
        old = {
            "theme": "dark",
            "expert": 1,
            "old_switch": True,
            "learn": {"hidden": True},
            "onboarding": {"done": True},
        }
        conn.execute("UPDATE users SET settings = ? WHERE id = ?", (json.dumps(old), admin["id"]))
        conn.commit()
    finally:
        conn.close()
    s = client.get("/api/me").json()["user"]["settings"]
    assert s == {**defaults(), "theme": "dark"}
    r = client.put("/api/me/settings", json={"settings": {"accent": "teal"}})
    assert r.status_code == 200 and r.json()["settings"] == {**defaults(), "theme": "dark", "accent": "teal"}
    conn = db.connect()
    try:
        stored = json.loads(conn.execute("SELECT settings FROM users WHERE id = ?", (admin["id"],)).fetchone()[0])
    finally:
        conn.close()
    # learn/onboarding and unknown old keys stay untouched, the account settings are stored in full and clean
    assert stored["learn"] == {"hidden": True} and stored["onboarding"] == {"done": True}
    assert stored["old_switch"] is True
    assert stored["expert"] is False and stored["accent"] == "teal" and stored["theme"] == "dark"


def test_put_strict(client, admin):
    for bad in (
        {"nope": True},
        {"precheck": 1},
        {"first_layer": "true"},
        {"theme": None},
        {"precheck_hidden": "a"},
        {"language": "EN"},
    ):
        r = client.put("/api/me/settings", json={"settings": bad})
        assert r.status_code == 422, bad
    assert client.get("/api/me").json()["user"]["settings"] == defaults()
    # empty change: nothing happens
    assert client.put("/api/me/settings", json={"settings": {}}).json()["settings"] == defaults()


def test_new_account_defaults(client, admin):
    s = client.get("/api/me").json()["user"]["settings"]
    assert s == defaults()
