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


# --- Snapmaker Space and MakerOnline: model pages rebuilt from what the sites deliver ------------------

_SNAP_DATA = (
    '1f:["$","$L22",null,{"meta":{"modelId":"61973","numericModelId":"61973","creatorId":"1","title":"Xmas Tree '
    'Fidget \\u201cToy\\u201d","description":"$23","author":"ask\\"pete","image":"https://cdn-model.snapmaker.com/a.gif",'
    '"licenseInfo":{"name":"CC BY-NC-SA 4.0","nameKey":"cc-by-nc-sa"},"printConfigs":[]}}]'
)


def _snap_page(data: str = _SNAP_DATA, og_type: str = "article") -> str:
    import json as _json

    push = f"<script>self.__next_f.push([1,{_json.dumps(data)}])</script>"
    return (
        '<html><head><meta property="og:title" content="Xmas Tree Fidget &quot;Toy&quot; | Snapmaker Space"/>'
        f'<meta property="og:type" content="{og_type}"/>'
        '<meta property="og:image" content="https://cdn-model.snapmaker.com/a.gif"/></head>'
        f"<body>{push}</body></html>"
    )


_MO_PAGE = (
    '<html><head><meta data-n-head="ssr" data-hid="og:title" property="og:title" content="Knitted Christmas Tree">'
    '<meta data-n-head="ssr" data-hid="og:image" property="og:image" content="https://cdn-acop.makeronline.com/t.png">'
    "</head><body><script>window.__NUXT__=(function(a){return {}}(0))</script></body></html>"
)


def _fake_pages(monkeypatch, pages: dict, seen: list | None = None):
    """GET answers per address: str = page (200), int = status, tuple = (status, location)."""
    import httpx

    async def fake_get(self, url, *, headers=None, **kw):
        if seen is not None:
            seen.append(url)
        a = pages.get(url, 404)
        if isinstance(a, str):
            return httpx.Response(200, text=a)
        if isinstance(a, tuple):
            return httpx.Response(a[0], headers={"location": a[1]})
        return httpx.Response(a)

    monkeypatch.setattr(importer._Session, "get", fake_get)


def test_snapmaker_title_cover_and_hint(client, admin, monkeypatch):
    seen = []
    _fake_pages(monkeypatch, {"https://space.snapmaker.com/en/model/61973-xmas-tree": _snap_page()}, seen)
    url = "https://space.snapmaker.com/de/model/61973-xmas-tree#profileId-66757"
    r = client.post("/api/import/resolve", json={"url": url, "lang": "de"})
    assert r.status_code == 200, r.text
    d = r.json()
    assert seen == ["https://space.snapmaker.com/en/model/61973-xmas-tree"]  # German isn't offered, English page
    assert d["source"] == "snapmaker" and d["title"] == "Xmas Tree Fidget \u201cToy\u201d"
    assert d["author"] == 'ask"pete' and d["license"] == "CC BY-NC-SA 4.0"
    assert d["cover"] == "https://cdn-model.snapmaker.com/a.gif"
    assert d["needs_browser"] is True and d["reason"] == "snapmaker_login" and d["files"] == []
    assert d["link"] == url
    # Chinese is offered
    _fake_pages(monkeypatch, {"https://space.snapmaker.com/zh/model/61973-xmas-tree": _snap_page()}, seen)
    assert client.post("/api/import/resolve", json={"url": url, "lang": "zh-CN"}).status_code == 200
    assert seen[-1] == "https://space.snapmaker.com/zh/model/61973-xmas-tree"


def test_snapmaker_link_without_name_follows_the_page_redirect(client, admin, monkeypatch):
    seen = []
    pages = {
        # without the model's name in the address the page has no data, only where it belongs
        "https://space.snapmaker.com/en/model/61973": _snap_page(
            data='0:["NEXT_REDIRECT;replace;/en/model/61973-xmas-tree;308;"]'
        ),
        "https://space.snapmaker.com/en/model/61973-xmas-tree": _snap_page(),
    }
    _fake_pages(monkeypatch, pages, seen)
    d = client.post("/api/import/resolve", json={"url": "https://space.snapmaker.com/model/61973"}).json()
    assert d["author"] == 'ask"pete' and len(seen) == 2


def test_snapmaker_title_from_og_when_data_changes(client, admin, monkeypatch):
    _fake_pages(monkeypatch, {"https://space.snapmaker.com/en/model/5": _snap_page(data="")})
    d = client.post("/api/import/resolve", json={"url": "space.snapmaker.com/model/5"}).json()
    assert d["title"] == 'Xmas Tree Fidget "Toy"' and d["author"] is None and d["license"] is None


def test_snapmaker_errors(client, admin, monkeypatch):
    def code(url):
        return client.post("/api/import/resolve", json={"url": url}).json()["detail"]["code"]

    # unknown or private model: the site answers with its start page
    _fake_pages(monkeypatch, {"https://space.snapmaker.com/en/model/9": _snap_page(data="", og_type="website")})
    assert code("https://space.snapmaker.com/en/model/9") == "link_not_found"
    # sign-in page on another host
    _fake_pages(monkeypatch, {"https://space.snapmaker.com/en/model/9": (307, "https://id.snapmaker.com/?r=x")})
    assert code("https://space.snapmaker.com/en/model/9") == "link_forbidden"
    _fake_pages(monkeypatch, {"https://space.snapmaker.com/en/model/9": 403})
    r = client.post("/api/import/resolve", json={"url": "https://space.snapmaker.com/en/model/9"})
    assert r.status_code == 502 and r.json()["detail"] == {"code": "link_forbidden", "status": 403}
    _fake_pages(monkeypatch, {"https://space.snapmaker.com/en/model/9": 503})
    assert code("https://space.snapmaker.com/en/model/9") == "link_unreachable"
    assert code("https://space.snapmaker.com/en/models") == "link_no_model"


def test_snapmaker_redirect_on_same_host(client, admin, monkeypatch):
    pages = {
        "https://space.snapmaker.com/en/model/7": (308, "/en/model/7-haken"),
        "https://space.snapmaker.com/en/model/7-haken": _snap_page(_SNAP_DATA.replace("61973", "7")),
    }
    _fake_pages(monkeypatch, pages)
    d = client.post("/api/import/resolve", json={"url": "https://space.snapmaker.com/model/7"}).json()
    assert d["author"] == 'ask"pete'


def test_makeronline_title_cover_and_hint(client, admin, monkeypatch):
    seen = []
    _fake_pages(monkeypatch, {"https://www.makeronline.com/en/model/m/863400.html": _MO_PAGE}, seen)
    url = "https://www.makeronline.com/en/model/Knitted%20Christmas%20Tree/863400.html?trackModuleType=1"
    d = client.post("/api/import/resolve", json={"url": url, "lang": "de"}).json()
    assert d["source"] == "makeronline" and d["title"] == "Knitted Christmas Tree"
    assert d["cover"] == "https://cdn-acop.makeronline.com/t.png"
    assert d["needs_browser"] is True and d["reason"] == "makeronline_login" and d["files"] == []
    assert d["link"] == url
    # without language and slug in the link
    d = client.post("/api/import/resolve", json={"url": "makeronline.com/model/863400.html"}).json()
    assert d["title"] == "Knitted Christmas Tree"


def test_makeronline_errors(client, admin, monkeypatch):
    def code(url):
        return client.post("/api/import/resolve", json={"url": url}).json()["detail"]["code"]

    _fake_pages(monkeypatch, {})
    assert code("https://www.makeronline.com/en/model/x/1.html") == "link_not_found"
    assert code("https://www.makeronline.com/en/allModel/all/all/0.html") == "link_no_model"
    _fake_pages(monkeypatch, {"https://www.makeronline.com/en/model/m/1.html": "<html><head></head></html>"})
    assert code("https://www.makeronline.com/en/model/x/1.html") == "link_not_found"


def test_snapmaker_orca_link_is_a_direct_link(client, admin, monkeypatch):
    """The app hands the file of snapmaker-orca://open?file=… on as <file>#name=…, like OrcaSlicer's links."""

    async def ok(url):
        return None

    monkeypatch.setattr(importer, "_check_url", ok)
    for host in ("models.snapmaker.com", "space.snapmaker.com"):
        url = f"https://{host}/models/download/x/a.3mf?sign=1#name=Gear%20Xmas%20Tree.3mf"
        r = client.post("/api/import/resolve", json={"url": url})
        assert r.status_code == 200, (host, r.text)
        assert r.json()["source"] == "direct" and r.json()["files"][0]["name"] == "Gear Xmas Tree.3mf"


def test_snapmaker_error_text_is_not_stored(client, admin, monkeypatch, tmp_path):
    """An expired or broken download link answers 200 with a short text, it must not land in the library."""
    _fake_fetch(monkeypatch, tmp_path, "Gear Xmas Tree.3mf", b"Missing required parameters")
    r = client.post("/api/import/fetch", json={"ref": "direct", "url": "https://space.snapmaker.com/models/download/a"})
    assert r.status_code == 400 and r.json()["detail"]["code"] == "file_broken"
    assert client.get("/api/files").json()["files"] == []
