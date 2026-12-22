"""Open from link: without internet, downloads are faked."""

import shutil
import zipfile

from app import importer

from .test_library import _stl


def _fake_fetch(monkeypatch, tmp_path, name, data, seen=None):
    src = tmp_path / "src.bin"
    src.write_bytes(data)

    async def fake(ref, url, token, dest, lang=None):
        if seen is not None:
            seen["lang"] = lang
        shutil.copy(src, dest)
        return name

    monkeypatch.setattr(importer, "_fetch_source", fake)


def _zip(entries: dict) -> bytes:
    import io

    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        for n, d in entries.items():
            z.writestr(n, d)
    return b.getvalue()


def test_direct_model(client, admin, monkeypatch, tmp_path):
    _fake_fetch(monkeypatch, tmp_path, "teil.stl", _stl())
    r = client.post("/api/import/fetch", json={"ref": "direct", "url": "https://example.com/teil.stl"})
    assert r.status_code == 200, r.text
    assert r.json()["file"]["name"] == "teil.stl"
    assert [f["name"] for f in client.get("/api/files").json()["files"]] == ["teil.stl"]


def test_zip_pack(client, admin, monkeypatch, tmp_path):
    data = _zip({"a/Deckel.stl": _stl(), "a/Boden.stl": _stl(12), "__MACOSX/._Deckel.stl": b"x", "liesmich.txt": b"hi"})
    _fake_fetch(monkeypatch, tmp_path, "paket.zip", data)
    r = client.post("/api/import/fetch", json={"ref": "direct", "url": "https://example.com/paket.zip"}).json()
    assert [e["name"] for e in r["entries"]] == ["Deckel.stl", "Boden.stl"]
    boden = r["entries"][1]["entry"]
    f = client.post("/api/import/fetch", json={"pack": r["pack"], "entry": boden}).json()["file"]
    assert f["name"] == "Boden.stl"
    # no model in the entry, foreign package
    assert client.post("/api/import/fetch", json={"pack": r["pack"], "entry": 3}).status_code == 400
    assert client.post("/api/import/fetch", json={"pack": "x" * 16, "entry": 0}).status_code == 410


def test_zip_single_and_3mf(client, admin, monkeypatch, tmp_path):
    _fake_fetch(monkeypatch, tmp_path, "nur.zip", _zip({"x/Haken.stl": _stl()}))
    assert client.post("/api/import/fetch", json={"ref": "direct"}).json()["file"]["name"] == "Haken.stl"
    _fake_fetch(monkeypatch, tmp_path, "leer.zip", _zip({"a.txt": b"x"}))
    assert client.post("/api/import/fetch", json={"ref": "direct"}).json()["detail"]["code"] == "pack_empty"
    _fake_fetch(monkeypatch, tmp_path, "bild.png", b"\x89PNG....")
    assert client.post("/api/import/fetch", json={"ref": "direct"}).json()["detail"]["code"] == "file_type"


def test_blocked_links(client, admin):
    for u in [
        "http://192.168.1.1/a.stl",
        "http://localhost:8321/x",
        "http://127.0.0.1/a.stl",
        "file:///etc/passwd",
        "ftp://example.com/a.stl",
    ]:
        r = client.post("/api/import/resolve", json={"url": u})
        assert r.status_code == 400 and r.json()["detail"]["code"] in ("link_private", "link_invalid"), (u, r.text)


def test_makerworld_needs_token(client, admin):
    r = client.post("/api/import/fetch", json={"ref": "makerworld:123"})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "makerworld_login"


def test_token_never_returned(client, admin, monkeypatch):
    class Resp:
        status_code = 200

        def json(self):
            return {"name": "anna"}

    async def fake_get(self, url, **kw):
        assert kw["headers"]["Authorization"] == "Bearer " + "t" * 40
        return Resp()

    monkeypatch.setattr(importer.httpx.AsyncClient, "get", fake_get)
    r = client.put("/api/import/accounts/makerworld", json={"token": "Bearer " + "t" * 40})
    assert r.status_code == 200 and r.json()["makerworld"]["connected"] and "t" * 40 not in r.text
    assert "t" * 40 not in client.get("/api/import/accounts").text
    assert "t" * 40 not in client.get("/api/auth/me").text
    assert client.put("/api/import/accounts/makerworld", json={"token": ""}).json()["makerworld"]["connected"] is False


def test_zip_upload(client, admin):
    data = _zip({"Deckel.stl": _stl(), "Boden.stl": _stl(12)})
    r = client.post("/api/import/upload", files={"file": ("thing.zip", data, "application/zip")}).json()
    assert len(r["entries"]) == 2
    f = client.post("/api/import/fetch", json={"pack": r["pack"], "entry": r["entries"][0]["entry"]}).json()["file"]
    assert f["name"] == "Deckel.stl"
    assert client.post("/api/import/upload", files={"file": ("x.stl", _stl(), "model/stl")}).status_code == 400


def test_hint_name():
    h = importer._hint_name
    assert h("https://cdn.example.com/a1b2c3?sig=x#name=Gengar%20Hut.3mf") == "Gengar Hut.3mf"
    assert h("https://cdn.example.com/f.3mf#name=..%2F..%2Fboese.stl") == "boese.stl"
    assert h("https://cdn.example.com/f.3mf#name=bild.png") == ""
    assert h("https://cdn.example.com/f.3mf") == ""


def test_direct_with_name_hint(client, admin, monkeypatch):
    seen = {}

    async def fake_download(client_, url, dest, headers=None):
        seen["url"] = url
        dest.write_bytes(_stl())
        return "a1b2c3"

    async def ok(url):
        return None

    monkeypatch.setattr(importer, "_download", fake_download)
    monkeypatch.setattr(importer, "_check_url", ok)
    url = "https://cdn.example.com/a1b2c3?sig=x#name=Haken%20klein.stl"
    r = client.post("/api/import/resolve", json={"url": url}).json()
    assert r["files"][0]["name"] == "Haken klein.stl"
    f = client.post("/api/import/fetch", json={"ref": "direct", "url": url}).json()["file"]
    assert f["name"] == "Haken klein.stl"
    assert seen["url"] == "https://cdn.example.com/a1b2c3?sig=x"


def test_search_printables(client, admin, monkeypatch):
    seen = {}

    async def fake_get_json(c, method, url, **kw):
        seen.update(kw["json"]["variables"])
        seen["accept"] = c.headers["accept-language"]
        return {
            "data": {
                "searchPrints2": {
                    "totalCount": 30,
                    "items": [
                        {
                            "id": "359285",
                            "name": "KLAMMA",
                            "slug": "klamma-clip",
                            "image": {"filePath": "media/a.png"},
                            "user": {"publicUsername": "FH"},
                            "likesCount": 5,
                            "downloadCount": 9,
                        }
                    ],
                }
            }
        }

    monkeypatch.setattr(importer, "_get_json", fake_get_json)
    r = client.get("/api/import/search", params={"q": " clip ", "order": "popular", "offset": 24, "lang": "de"})
    assert r.status_code == 200, r.text
    d = r.json()
    assert seen == {"q": "clip", "limit": 24, "offset": 24, "o": "popular", "accept": "de"}
    assert d["items"][0] == {
        "id": "359285",
        "title": "KLAMMA",
        "author": "FH",
        "cover": "https://media.printables.com/media/a.png",
        "likes": 5,
        "downloads": 9,
        "url": "https://www.printables.com/model/359285-klamma-clip",
    }
    assert d["more"] is True  # 24 + 1 < 30
    assert client.get("/api/import/search", params={"q": "  "}).status_code == 400


def test_site_lang():
    sl = importer.site_lang
    assert [sl(x) for x in ("de", "de-DE", "DE_at", "fr", "ja-JP", "en-GB")] == ["de", "de", "de", "fr", "ja", "en"]
    # unknown or empty → English
    assert [sl(x) for x in ("", None, "xx", "nl", "zh-CN", "de;q=0.9")] == ["en", "en", "en", "en", "en", "de"]


_DESIGN = {
    "id": 7,
    "title": "Haken",
    "coverUrl": "https://img/c.png",
    "license": "BY",
    "defaultInstanceId": 2,
    "designCreator": {"name": "maker"},
    "instances": [
        {
            "id": 1,
            "title": "",
            "materialCnt": 4,
            "profileId": 11,
            "extention": {"modelInfo": {"compatibility": {"devProductName": "P1S"}, "f3mf": {"size": 1000}}},
        },
        {"id": 2, "title": "Schnell", "materialCnt": 1, "profileId": 12, "extention": {}},
    ],
}


def test_makerworld_language_and_no_fixed_words(client, admin, monkeypatch):
    seen = []

    async def fake_get_json(c, method, url, **kw):
        seen.append((url, c.headers["accept-language"]))
        return _DESIGN

    monkeypatch.setattr(importer, "_get_json", fake_get_json)
    monkeypatch.setattr(importer, "get_secret", lambda conn, uid, key: "t" * 40)
    for lang, want in (("de", "de"), ("fr-FR", "fr"), ("xx", "en"), (None, "en")):
        body = {"url": "https://makerworld.com/de/models/7#profileId-11"}
        if lang:
            body["lang"] = lang
        r = client.post("/api/import/resolve", json=body)
        assert r.status_code == 200, r.text
        assert seen[-1] == ("https://makerworld.com/api/v1/design-service/design/7", want)
    files = r.json()["files"]
    # profile from the link first; title of the design when the profile has none; the app adds its own words
    assert [f["ref"] for f in files] == ["makerworld:1", "makerworld:2"]
    assert files[0]["name"] == "Haken.3mf" and files[0]["note"] == "P1S" and files[0]["materials"] == 4
    assert files[1]["name"] == "Schnell.3mf" and files[1]["note"] == "" and files[1]["materials"] == 1
    assert "Filament" not in r.text and "Profil" not in r.text


def test_makerworld_without_any_title(monkeypatch):
    import asyncio

    async def fake_get_json(c, method, url, **kw):
        return {**_DESIGN, "title": "", "instances": [_DESIGN["instances"][0]]}

    monkeypatch.setattr(importer, "_get_json", fake_get_json)
    out = asyncio.run(importer.resolve_url("https://makerworld.com/en/models/7", True, "en"))
    assert out["files"][0]["name"] == ""  # the app shows "Profile" / "Profil"


def test_fetch_passes_language(client, admin, monkeypatch, tmp_path):
    seen = {}
    _fake_fetch(monkeypatch, tmp_path, "teil.stl", _stl(), seen)
    r = client.post("/api/import/fetch", json={"ref": "direct", "url": "https://example.com/teil.stl", "lang": "de"})
    assert r.status_code == 200, r.text
    assert seen["lang"] == "de"


def test_client_sends_language():
    import asyncio

    async def run():
        async with importer._client("de-AT") as c:
            assert c.headers["accept-language"] == "de"
        async with importer._client() as c:
            assert c.headers["accept-language"] == "en"

    asyncio.run(run())
