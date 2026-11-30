"""Öffnen per Link: ohne Internet, Downloads werden nachgebildet."""
import shutil
import zipfile

from app import importer

from .test_library import _stl


def _fake_fetch(monkeypatch, tmp_path, name, data):
    src = tmp_path / "src.bin"
    src.write_bytes(data)

    async def fake(ref, url, token, dest):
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
    # kein Modell im Eintrag, fremdes Paket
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
    for u in ["http://192.168.1.1/a.stl", "http://localhost:8321/x", "http://127.0.0.1/a.stl", "file:///etc/passwd",
              "ftp://example.com/a.stl"]:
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
        return {"data": {"searchPrints2": {"totalCount": 30, "items": [
            {"id": "359285", "name": "KLAMMA", "slug": "klamma-clip", "image": {"filePath": "media/a.png"},
             "user": {"publicUsername": "FH"}, "likesCount": 5, "downloadCount": 9}]}}}

    monkeypatch.setattr(importer, "_get_json", fake_get_json)
    r = client.get("/api/import/search", params={"q": " clip ", "order": "popular", "offset": 24})
    assert r.status_code == 200, r.text
    d = r.json()
    assert seen == {"q": "clip", "limit": 24, "offset": 24, "o": "popular"}
    assert d["items"][0] == {"id": "359285", "title": "KLAMMA", "author": "FH",
                             "cover": "https://media.printables.com/media/a.png", "likes": 5, "downloads": 9,
                             "url": "https://www.printables.com/model/359285-klamma-clip"}
    assert d["more"] is True  # 24 + 1 < 30
    assert client.get("/api/import/search", params={"q": "  "}).status_code == 400
