"""Open from link: load a model from Printables, MakerWorld or a direct link and put it into the library.

Flow: `resolve` recognises the site and returns title, image and the downloadable files, `fetch` loads one of them.
ZIP packages with several models are kept briefly (`imports/`), the choice comes with a second `fetch`.

- Printables: public GraphQL API, no sign-in.
- MakerWorld: model data without sign-in, the download needs the token of your own Bambu account
  (per account in `user_secrets`, never returned). Without a token: download in the browser and drop it in.
- Thingiverse: site and API behind a Cloudflare check, only a hint to download in the browser.
- Snapmaker Space and MakerOnline: title and image from the public model page, files only with a sign-in on the site
  (MakerOnline also asks for a captcha), so a hint to download in the browser. Snapmaker's button
  "Open in Snapmaker Orca" (snapmaker-orca://open?file=…) opens Plateful's apps and arrives here as a direct link.
- Direct links to .stl/.3mf/.obj/.zip. No addresses in the home network or on the server itself.

Language: the app sends the language it runs in (`lang`), MakerWorld and Printables get it as Accept-Language,
so titles come in that language where the site has it. Unknown languages fall back to English. Snapmaker Space
and MakerOnline only have English and Chinese pages (`_page_lang`). Words that
Plateful adds itself (profile, number of filaments) are formatted by the app, not here.
"""

from __future__ import annotations

import asyncio
import html
import ipaddress
import json
import logging
import re
import secrets
import socket
import sqlite3
import time
import zipfile
from pathlib import Path
from urllib.parse import unquote, urljoin, urlparse

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from . import config, net
from .auth import current_user
from .db import get_db, row
from .engine import files3d
from .printing import receive_upload, store_model

log = logging.getLogger("plateful.importer")
router = APIRouter(prefix="/api/import", tags=["import"])

UA = "Plateful (home 3D printing)"
TIMEOUT = httpx.Timeout(30.0, connect=10.0)
PACK_KEEP = 3600
MAX_ENTRIES = 200

PRINTABLES_API = "https://api.printables.com/graphql/"
PRINTABLES_MEDIA = "https://media.printables.com/"
MAKERWORLD_API = "https://makerworld.com/api/v1/design-service"
BAMBU_PROFILE = "https://api.bambulab.com/v1/user-service/my/profile"

RE_PRINTABLES = re.compile(r"^(?:www\.)?printables\.com$")
RE_PRINTABLES_PATH = re.compile(r"^/(?:[a-z]{2}(?:-[a-z]{2})?/)?model/(\d+)")
RE_MAKERWORLD = re.compile(r"^(?:www\.)?makerworld\.com(?:\.cn)?$")
RE_MAKERWORLD_PATH = re.compile(r"^/(?:[a-z]{2}(?:-[a-z]{2})?/)?models/(\d+)")
RE_THINGIVERSE = re.compile(r"^(?:www\.)?thingiverse\.com$")
RE_SNAPMAKER = re.compile(r"^space\.snapmaker\.com$")
RE_SNAPMAKER_PATH = re.compile(r"^/(?:[a-z]{2}(?:-[a-z]{2})?/)?model/(\d+)((?:-[A-Za-z0-9-]*)?)")
RE_MAKERONLINE = re.compile(r"^(?:www\.)?makeronline\.com$")
RE_MAKERONLINE_PATH = re.compile(r"^/(?:[a-z]{2}(?:-[a-z]{2})?/)?model/(?:[^/]+/)?(\d+)\.html")
SNAPMAKER_PAGE = "https://space.snapmaker.com/{lang}/model/{id}{slug}"
MAKERONLINE_PAGE = "https://www.makeronline.com/{lang}/model/m/{id}.html"
MAX_PAGE = 4 * 1024 * 1024

MODEL_EXT = set(files3d.EXTENSIONS)

# Languages MakerWorld offers (makerworld.com/<lang>); anything else gets English
SITE_LANGS = {"en", "de", "fr", "es", "it", "ja", "ko"}
DEFAULT_LANG = "en"


def site_lang(lang: str | None) -> str:
    """'de', 'de-DE', 'de_AT' → 'de'; unknown or empty → 'en'."""
    code = re.split(r"[-_,;]", (lang or "").strip().lower(), maxsplit=1)[0]
    return code if code in SITE_LANGS else DEFAULT_LANG


class _Session:
    """Requests of one import through the shared app client (net.client()): its own headers and timeout, no own
    connection pool. Never follows redirects by itself (_download checks every target)."""

    def __init__(self, headers: dict) -> None:
        self.headers = httpx.Headers(headers)

    def _kw(self, headers: dict | None, kw: dict) -> dict:
        return {"headers": {**self.headers, **(headers or {})}, "timeout": TIMEOUT, "follow_redirects": False, **kw}

    async def request(self, method: str, url: str, *, headers: dict | None = None, **kw) -> httpx.Response:
        return await net.client().request(method, url, **self._kw(headers, kw))

    async def get(self, url: str, *, headers: dict | None = None, **kw) -> httpx.Response:
        return await net.client().get(url, **self._kw(headers, kw))

    def stream(self, method: str, url: str, *, headers: dict | None = None, **kw):
        return net.client().stream(method, url, **self._kw(headers, kw))

    async def __aenter__(self) -> _Session:
        return self

    async def __aexit__(self, *exc) -> None:
        return None


def _client(lang: str | None = None) -> _Session:
    return _Session({"User-Agent": UA, "Accept-Language": site_lang(lang)})


class ImportError_(Exception):
    # positional-only: "status" in extra is the site's HTTP status for the message, not the answer's
    def __init__(self, code: str, status: int = 400, /, **extra):
        super().__init__(code)
        self.code = code
        self.status = status
        self.extra = extra


def _fail(e: ImportError_) -> HTTPException:
    return HTTPException(e.status, {"code": e.code, **e.extra})


# --- Secrets per account (MakerWorld token) ----------------------------------------------


def get_secret(conn, user_id: int, key: str) -> str | None:
    r = row(conn.execute("SELECT value FROM user_secrets WHERE user_id = ? AND key = ?", (user_id, key)))
    return r["value"] if r else None


def set_secret(conn, user_id: int, key: str, value: str | None) -> None:
    if value:
        conn.execute(
            "INSERT INTO user_secrets(user_id, key, value, updated_at) VALUES (?,?,?,CURRENT_TIMESTAMP) "
            "ON CONFLICT(user_id, key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at",
            (user_id, key, value),
        )
    else:
        conn.execute("DELETE FROM user_secrets WHERE user_id = ? AND key = ?", (user_id, key))


# --- Network ---------------------------------------------------------------------------------


def _public_host(host: str) -> bool:
    """Only addresses on the internet: nothing in the home network, nothing on the server itself."""
    try:
        infos = socket.getaddrinfo(host, None)
    except OSError:
        return False
    for info in infos:
        ip = ipaddress.ip_address(info[4][0].split("%")[0])
        if not ip.is_global or ip.is_multicast:
            return False
    return bool(infos)


async def _check_url(url: str) -> None:
    u = urlparse(url)
    if u.scheme not in ("http", "https") or not u.hostname:
        raise ImportError_("link_invalid")
    if not await asyncio.to_thread(_public_host, u.hostname):
        raise ImportError_("link_private")


async def _get_json(client: _Session, method: str, url: str, **kw) -> dict:
    try:
        r = await client.request(method, url, **kw)
    except httpx.HTTPError:
        raise ImportError_("link_unreachable", 502) from None
    if r.status_code in (401, 403):
        raise ImportError_("link_forbidden", 502, status=r.status_code)
    if r.status_code >= 400:
        raise ImportError_("link_not_found" if r.status_code == 404 else "link_unreachable", 502)
    try:
        return r.json()
    except ValueError:
        raise ImportError_("link_unreachable", 502) from None


async def _get_page(client: _Session, url: str) -> str:
    """HTML of a public model page (follows redirects only on the same host, at most MAX_PAGE)."""
    host = urlparse(url).hostname
    try:
        for _ in range(4):
            r = await client.get(url, headers={"Accept": "text/html"})
            loc = r.headers.get("location")
            if r.status_code in (301, 302, 303, 307, 308) and loc:
                nxt = urljoin(url, loc)
                if urlparse(nxt).hostname != host:  # e.g. to a sign-in page
                    raise ImportError_("link_forbidden", 502, status=r.status_code)
                url = nxt
                continue
            break
    except httpx.HTTPError:
        raise ImportError_("link_unreachable", 502) from None
    if r.status_code in (401, 403):
        raise ImportError_("link_forbidden", 502, status=r.status_code)
    if r.status_code >= 400:
        raise ImportError_("link_not_found" if r.status_code in (404, 410) else "link_unreachable", 502)
    return r.text[:MAX_PAGE]


def _meta(page: str, prop: str) -> str:
    """Content of <meta property|name="prop" content="…">, unescaped, empty if missing."""
    for tag in re.findall(r"<meta\b[^>]*>", page, re.I):
        if re.search(rf'(?:property|name)=["\']{re.escape(prop)}["\']', tag, re.I):
            m = re.search(r'content=(?:"([^"]*)"|\'([^\']*)\')', tag, re.I)
            if m:
                return html.unescape(m.group(1) if m.group(1) is not None else m.group(2)).strip()
    return ""


def _page_lang(lang: str | None) -> str:
    """Snapmaker Space and MakerOnline have pages in English and Chinese only."""
    return "zh" if (lang or "").strip().lower().startswith("zh") else "en"


def _hint_name(url: str) -> str:
    """File name from "#name=…" (that's how the Mac app passes the name from slicer links), only with a model extension."""
    m = re.search(r"(?:^|&)name=([^&]+)", urlparse(url).fragment)
    if not m:
        return ""
    name = Path(unquote(m.group(1)).replace("\\", "/")).name.strip()[:200]
    return name if Path(name).suffix.lower() in MODEL_EXT | {".zip"} else ""


def _filename(resp: httpx.Response, url: str) -> str:
    cd = resp.headers.get("content-disposition", "")
    m = re.search(r"filename\*=(?:UTF-8'')?([^;]+)", cd, re.I) or re.search(r'filename="?([^";]+)"?', cd, re.I)
    name = unquote(m.group(1).strip()) if m else unquote(Path(urlparse(url).path).name)
    return Path(name.replace("\\", "/")).name[:200] or "model"


async def _download(client: _Session, url: str, dest: Path, headers: dict | None = None) -> str:
    """Downloads url to dest (limit MAX_UPLOAD_MB), follows redirects itself and checks every target.
    Returns the file name."""
    limit = config.MAX_UPLOAD_MB * 1024 * 1024
    for _ in range(6):
        await _check_url(url)
        try:
            async with client.stream("GET", url, headers=headers or {}) as r:
                if r.status_code in (301, 302, 303, 307, 308) and r.headers.get("location"):
                    url = urljoin(url, r.headers["location"])
                    headers = None  # never pass credentials on to another address
                    continue
                if r.status_code in (401, 403):
                    raise ImportError_("link_forbidden", 502, status=r.status_code)
                if r.status_code >= 400:
                    raise ImportError_("link_not_found" if r.status_code == 404 else "link_unreachable", 502)
                if int(r.headers.get("content-length") or 0) > limit:
                    raise ImportError_("file_too_big", 413, max_mb=config.MAX_UPLOAD_MB)
                size = 0
                with open(dest, "wb") as out:
                    async for chunk in r.aiter_bytes(1024 * 1024):
                        size += len(chunk)
                        if size > limit:
                            raise ImportError_("file_too_big", 413, max_mb=config.MAX_UPLOAD_MB)
                        await asyncio.to_thread(out.write, chunk)  # slow storage must not hold the loop
                return _filename(r, url)
        except httpx.HTTPError:
            raise ImportError_("link_unreachable", 502) from None
    raise ImportError_("link_unreachable", 502)


# --- Recognise sites ----------------------------------------------------------------------


def _wanted(name: str) -> bool:
    ext = Path(name).suffix.lower()
    return ext in MODEL_EXT or ext == ".zip"


async def _printables(client: _Session, pid: str) -> dict:
    q = (
        "query($id: ID!) { print(id: $id) { id name slug image { filePath } user { publicUsername } "
        "license { name } stls { id name fileSize } otherFiles { id name fileSize } } }"
    )
    d = await _get_json(client, "POST", PRINTABLES_API, json={"query": q, "variables": {"id": pid}})
    p = (d.get("data") or {}).get("print")
    if not p:
        raise ImportError_("link_not_found", 404)
    files = []
    for kind, key in (("stl", "stls"), ("other", "otherFiles")):
        for f in p.get(key) or []:
            if _wanted(f.get("name") or ""):
                files.append(
                    {"ref": f"printables:{p['id']}:{f['id']}:{kind}", "name": f["name"], "size": f.get("fileSize")}
                )
    img = (p.get("image") or {}).get("filePath")
    return {
        "source": "printables",
        "title": p.get("name") or "",
        "author": (p.get("user") or {}).get("publicUsername"),
        "license": (p.get("license") or {}).get("name"),
        "cover": PRINTABLES_MEDIA + img if img else None,
        "files": files,
    }


async def _makerworld(client: _Session, did: str, has_token: bool, link: str) -> dict:
    d = await _get_json(client, "GET", f"{MAKERWORLD_API}/design/{did}")
    if not d.get("id"):
        raise ImportError_("link_not_found", 404)
    files = []
    for i in d.get("instances") or []:
        info = (i.get("extention") or {}).get("modelInfo") or {}
        comp = (info.get("compatibility") or {}).get("devProductName")
        title = i.get("title") or d.get("title") or ""
        # the app names a profile without title and adds the number of filaments in its language
        files.append(
            {
                "ref": f"makerworld:{i['id']}",
                "name": title + ".3mf" if title else "",
                "size": (info.get("f3mf") or {}).get("size"),
                "note": comp or "",
                "materials": int(i.get("materialCnt") or 0),
                "cover": i.get("cover"),
                "default": i.get("id") == d.get("defaultInstanceId"),
                "profile": str(i.get("profileId") or ""),
            }
        )
    files.sort(key=lambda f: not f["default"])
    out = {
        "source": "makerworld",
        "title": d.get("title") or "",
        "author": (d.get("designCreator") or {}).get("name"),
        "license": d.get("license"),
        "cover": d.get("coverUrl"),
        "files": files,
    }
    if not has_token:
        out.update(files=[], needs_browser=True, reason="makerworld_login", link=link)
    return out


def _next_data(page: str) -> str:
    """Data of a Next.js page (self.__next_f.push([1,"…"])) as one text."""
    out = []
    for m in re.finditer(r'self\.__next_f\.push\(\[1,("(?:[^"\\]|\\.)*")\]\)', page):
        try:
            out.append(json.loads(m.group(1)))
        except ValueError:
            continue
    return "".join(out)


def _json_str(text: str, key: str, start: int = 0, span: int = 4000) -> str:
    """Value of the first "key":"…" in text[start:start+span], empty if missing."""
    m = re.search(rf'"{re.escape(key)}":("(?:[^"\\]|\\.)*")', text[start : start + span])
    if not m:
        return ""
    try:
        return str(json.loads(m.group(1))).strip()
    except ValueError:
        return ""


async def _snapmaker(client: _Session, mid: str, slug: str, lang: str | None, link: str) -> dict:
    pl = _page_lang(lang)
    page = await _get_page(client, SNAPMAKER_PAGE.format(lang=pl, id=mid, slug=slug))
    data = _next_data(page)
    at = data.find(f'"numericModelId":"{mid}"')
    # the model's data only comes on its page with the right name in the address, otherwise the page redirects there
    nxt = re.search(rf"NEXT_REDIRECT;\w+;/{pl}/model/{mid}(-[A-Za-z0-9-]*);", data) if at < 0 else None
    if nxt:
        page = await _get_page(client, SNAPMAKER_PAGE.format(lang=pl, id=mid, slug=nxt.group(1)))
        data = _next_data(page)
        at = data.find(f'"numericModelId":"{mid}"')
    if at < 0 and _meta(page, "og:type") != "article":
        raise ImportError_("link_not_found", 404)  # unknown, removed or private: the site shows its start page
    title = _json_str(data, "title", at) if at >= 0 else ""
    if not title:
        title = re.sub(r"\s*\|\s*Snapmaker Space\s*$", "", _meta(page, "og:title"))
    lic = data.find('"licenseInfo":', at) if at >= 0 else -1
    return {
        "source": "snapmaker",
        "title": title,
        "author": (_json_str(data, "author", at) if at >= 0 else "") or None,
        "license": (_json_str(data, "name", lic, 200) if lic >= 0 else "") or None,
        "cover": _meta(page, "og:image") or None,
        "files": [],
        "needs_browser": True,
        "reason": "snapmaker_login",
        "link": link,
    }


async def _makeronline(client: _Session, mid: str, lang: str | None, link: str) -> dict:
    page = await _get_page(client, MAKERONLINE_PAGE.format(lang=_page_lang(lang), id=mid))
    title = _meta(page, "og:title")
    if not title:
        raise ImportError_("link_not_found", 404)
    return {
        "source": "makeronline",
        "title": title,
        "cover": _meta(page, "og:image") or None,
        "files": [],
        "needs_browser": True,
        "reason": "makeronline_login",
        "link": link,
    }


async def resolve_url(url: str, has_mw_token: bool, lang: str | None = None) -> dict:
    url = url.strip()
    if re.match(r"^[a-z][a-z0-9+.-]*:", url, re.I) and not re.match(r"^https?://", url, re.I):
        raise ImportError_("link_invalid")
    if not re.match(r"^https?://", url, re.I):
        url = "https://" + url
    u = urlparse(url)
    host = (u.hostname or "").lower()
    async with _client(lang) as client:
        if RE_PRINTABLES.match(host):
            m = RE_PRINTABLES_PATH.match(u.path)
            if not m:
                raise ImportError_("link_no_model")
            out = await _printables(client, m.group(1))
        elif RE_MAKERWORLD.match(host):
            m = RE_MAKERWORLD_PATH.match(u.path)
            if not m:
                raise ImportError_("link_no_model")
            out = await _makerworld(client, m.group(1), has_mw_token, url)
            # profile from the link (#profileId-123) to the front
            pm = re.search(r"profileId-(\d+)", u.fragment or "")
            if pm and out["files"]:
                out["files"].sort(key=lambda f: f.get("profile") != pm.group(1))
        elif RE_SNAPMAKER.match(host) and not u.path.startswith("/models/download/"):
            # download links (from snapmaker-orca://) are direct links, everything else should be a model page
            m = RE_SNAPMAKER_PATH.match(u.path)
            if not m:
                raise ImportError_("link_no_model")
            out = await _snapmaker(client, m.group(1), m.group(2), lang, url)
        elif RE_MAKERONLINE.match(host):
            m = RE_MAKERONLINE_PATH.match(u.path)
            if not m:
                raise ImportError_("link_no_model")
            out = await _makeronline(client, m.group(1), lang, url)
        elif RE_THINGIVERSE.match(host):
            out = {
                "source": "thingiverse",
                "title": "",
                "files": [],
                "needs_browser": True,
                "reason": "thingiverse_blocked",
                "link": url,
            }
        else:
            await _check_url(url)
            name = _hint_name(url) or unquote(Path(u.path).name) or host
            out = {"source": "direct", "title": name, "files": [{"ref": "direct", "name": name, "size": None}]}
    out["url"] = url
    if not out.get("needs_browser") and not out["files"]:
        raise ImportError_("link_no_files")
    return out


# --- Download --------------------------------------------------------------------------------


def _imports_dir() -> Path:
    d = config.DATA_DIR / "imports"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _cleanup_packs() -> None:
    now = time.time()
    for p in _imports_dir().glob("*"):
        try:
            if now - p.stat().st_mtime > PACK_KEEP:
                p.unlink()
        except OSError:
            pass


def _is_3mf(path: Path) -> bool:
    try:
        with zipfile.ZipFile(path) as z:
            return any(n.lower() == "3d/3dmodel.model" for n in z.namelist())
    except zipfile.BadZipFile:
        return False


def _pack_entries(path: Path) -> list[dict]:
    try:
        z = zipfile.ZipFile(path)
    except zipfile.BadZipFile:
        raise ImportError_("file_broken") from None
    out = []
    with z:
        for i, info in enumerate(z.infolist()):
            n = info.filename
            if info.is_dir() or "__MACOSX" in n or Path(n).name.startswith("."):
                continue
            if Path(n).suffix.lower() in MODEL_EXT:
                out.append({"entry": i, "name": Path(n).name[:200], "path": n, "size": info.file_size})
            if len(out) >= MAX_ENTRIES:
                break
    return out


def _extract(path: Path, entry: int, dest: Path) -> str:
    limit = config.MAX_UPLOAD_MB * 1024 * 1024
    with zipfile.ZipFile(path) as z:
        infos = z.infolist()
        if not 0 <= entry < len(infos):
            raise ImportError_("pack_entry")
        info = infos[entry]
        if info.is_dir() or Path(info.filename).suffix.lower() not in MODEL_EXT:
            raise ImportError_("pack_entry")
        if info.file_size > limit:
            raise ImportError_("file_too_big", 413, max_mb=config.MAX_UPLOAD_MB)
        size = 0
        with z.open(info) as src, open(dest, "wb") as out:
            while chunk := src.read(1024 * 1024):
                size += len(chunk)
                if size > limit:
                    raise ImportError_("file_too_big", 413, max_mb=config.MAX_UPLOAD_MB)
                out.write(chunk)
        return Path(info.filename).name[:200]


async def _fetch_source(ref: str, url: str, token: str | None, dest: Path, lang: str | None = None) -> str:
    async with _client(lang) as client:
        if ref.startswith("printables:"):
            _, pid, fid, kind = (ref.split(":") + ["", "", "", ""])[:4]
            if not (pid.isdigit() and fid.isdigit() and kind in ("stl", "other")):
                raise ImportError_("link_invalid")
            # values checked above (digits, fixed kind), so directly in the text
            q = (
                f'mutation {{ getDownloadLink(id: "{fid}", printId: "{pid}", fileType: {kind}, '
                f"source: model_detail) {{ ok output {{ link }} }} }}"
            )
            d = await _get_json(client, "POST", PRINTABLES_API, json={"query": q})
            link = (((d.get("data") or {}).get("getDownloadLink") or {}).get("output") or {}).get("link")
            if not link:
                raise ImportError_("link_unreachable", 502)
            return await _download(client, link, dest)
        if ref.startswith("makerworld:"):
            iid = ref.split(":", 1)[1]
            if not iid.isdigit():
                raise ImportError_("link_invalid")
            if not token:
                raise ImportError_("makerworld_login", 409)
            auth = {"Authorization": f"Bearer {token}"}
            try:
                r = await client.get(f"{MAKERWORLD_API}/instance/{iid}/f3mf", params={"type": "download"}, headers=auth)
            except httpx.HTTPError:
                raise ImportError_("link_unreachable", 502) from None
            if r.status_code in (401, 403):
                raise ImportError_("makerworld_token", 409)
            if r.status_code >= 400:
                raise ImportError_("link_unreachable", 502)
            try:
                d = r.json()
            except ValueError:
                raise ImportError_("link_unreachable", 502) from None
            link = d.get("url")
            if not link:
                raise ImportError_(
                    "makerworld_token" if d.get("code") else "link_unreachable", 409 if d.get("code") else 502
                )
            name = await _download(client, link, dest)
            want = Path(d.get("name") or "").name
            return want[:200] if want else name
        if ref == "direct":
            name = await _download(client, url.split("#", 1)[0], dest)
            return _hint_name(url) or name
    raise ImportError_("link_invalid")


async def _finish(conn, user: dict, tmp: Path, name: str, digest: tuple[str, int] | None = None) -> dict:
    """Evaluate a downloaded file: model → {file}; ZIP with one model → {file}; with several → {pack, entries}.
    digest: (sha256, size) of tmp, if already computed while receiving."""
    work = _imports_dir()
    if Path(name).suffix.lower() in MODEL_EXT:
        return {"file": await store_model(conn, user, tmp, name, digest)}
    is_zip = zipfile.is_zipfile(tmp)
    if is_zip and await asyncio.to_thread(_is_3mf, tmp):
        return {"file": await store_model(conn, user, tmp, Path(name).stem + ".3mf", digest)}
    if not is_zip:
        raise ImportError_("file_type")
    entries = await asyncio.to_thread(_pack_entries, tmp)
    if not entries:
        raise ImportError_("pack_empty")
    if len(entries) == 1:
        one = work / f"{user['id']}-{secrets.token_urlsafe(8)}.part"
        try:
            n = await asyncio.to_thread(_extract, tmp, entries[0]["entry"], one)
            return {"file": await store_model(conn, user, one, n)}
        finally:
            one.unlink(missing_ok=True)
    pid = secrets.token_urlsafe(12)
    tmp.rename(work / f"{user['id']}-{pid}.zip")
    return {"pack": pid, "name": name, "entries": entries}


class ResolveIn(BaseModel):
    url: str = Field(min_length=4, max_length=4000)
    lang: str = Field(default="", max_length=20)


@router.post("/resolve")
async def resolve(body: ResolveIn, user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    try:
        return await resolve_url(body.url, bool(get_secret(conn, user["id"], "makerworld_token")), body.lang)
    except ImportError_ as e:
        raise _fail(e) from None


SEARCH_ORDER = {"best": "best_match", "popular": "popular", "new": "latest"}
_PRINTABLES_SEARCH = (
    "query($q: String!, $limit: Int, $offset: Int, $o: SearchChoicesEnum) { "
    "searchPrints2(query: $q, limit: $limit, offset: $offset, ordering: $o) { totalCount items { "
    "id name slug image { filePath } user { publicUsername } likesCount downloadCount } } }"
)


async def search_printables(
    q: str, order: str = "best", offset: int = 0, limit: int = 24, lang: str | None = None
) -> dict:
    variables = {"q": q, "limit": limit, "offset": offset, "o": SEARCH_ORDER.get(order, "best_match")}
    async with _client(lang) as client:
        d = await _get_json(client, "POST", PRINTABLES_API, json={"query": _PRINTABLES_SEARCH, "variables": variables})
    if d.get("errors") and not d.get("data"):
        raise ImportError_("search_failed", 502)
    res = (d.get("data") or {}).get("searchPrints2") or {}
    items = []
    for p in res.get("items") or []:
        img = (p.get("image") or {}).get("filePath")
        items.append(
            {
                "id": p["id"],
                "title": p.get("name") or "",
                "author": (p.get("user") or {}).get("publicUsername"),
                "cover": PRINTABLES_MEDIA + img if img else None,
                "likes": p.get("likesCount"),
                "downloads": p.get("downloadCount"),
                "url": f"https://www.printables.com/model/{p['id']}-{p.get('slug') or ''}".rstrip("-"),
            }
        )
    total = res.get("totalCount") or 0
    return {"source": "printables", "items": items, "total": total, "more": offset + len(items) < total}


@router.get("/search")
async def search(q: str, order: str = "best", offset: int = 0, lang: str = "", user: dict = Depends(current_user)):
    """Search models on Printables (public API, no sign-in)."""
    q = q.strip()[:200]
    if not q:
        raise HTTPException(400, {"code": "search_empty"})
    try:
        return await search_printables(q, order, max(0, min(offset, 2000)), lang=lang[:20])
    except ImportError_ as e:
        raise _fail(e) from None


class FetchIn(BaseModel):
    url: str = Field(default="", max_length=4000)
    ref: str = Field(default="", max_length=100)
    pack: str = Field(default="", max_length=40)
    entry: int | None = None
    lang: str = Field(default="", max_length=20)


@router.post("/fetch")
async def fetch(body: FetchIn, user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    """Downloads a file. Model → {file}. ZIP with several models → {pack, entries}, then again with pack + entry."""
    _cleanup_packs()
    work = _imports_dir()
    try:
        if body.pack:
            if not re.fullmatch(r"[A-Za-z0-9_-]{10,40}", body.pack) or body.entry is None:
                raise ImportError_("pack_entry")
            pack = work / f"{user['id']}-{body.pack}.zip"
            if not pack.exists():
                raise ImportError_("pack_gone", 410)
            tmp = work / f"{user['id']}-{secrets.token_urlsafe(8)}.part"
            try:
                name = await asyncio.to_thread(_extract, pack, body.entry, tmp)
                return {"file": await store_model(conn, user, tmp, name)}
            finally:
                tmp.unlink(missing_ok=True)

        if not body.ref:
            raise ImportError_("link_invalid")
        token = get_secret(conn, user["id"], "makerworld_token") if body.ref.startswith("makerworld:") else None
        tmp = work / f"{user['id']}-{secrets.token_urlsafe(8)}.part"
        try:
            name = await _fetch_source(body.ref, body.url, token, tmp, body.lang)
            return await _finish(conn, user, tmp, name)
        finally:
            tmp.unlink(missing_ok=True)
    except ImportError_ as e:
        raise _fail(e) from None


@router.post("/upload")
async def upload_pack(request: Request, user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    """Drop a ZIP (e.g. downloaded from Thingiverse in the browser): treat it like a downloaded package.
    The body is streamed straight into the work folder (see printing.receive_upload)."""
    _cleanup_packs()

    def check(name: str) -> None:
        if Path(name).suffix.lower() != ".zip":
            raise HTTPException(400, {"code": "file_type"})

    tmp = _imports_dir() / f"{user['id']}-{secrets.token_urlsafe(8)}.part"
    try:
        name, digest = await receive_upload(request, tmp, "package.zip", check)
        return await _finish(conn, user, tmp, name, digest)
    except ImportError_ as e:
        raise _fail(e) from None
    finally:
        tmp.unlink(missing_ok=True)


# --- MakerWorld-Token ---------------------------------------------------------------------


@router.get("/accounts")
def accounts(user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    r = row(
        conn.execute(
            "SELECT updated_at FROM user_secrets WHERE user_id = ? AND key = 'makerworld_token'", (user["id"],)
        )
    )
    return {"makerworld": {"connected": bool(r), "updated_at": r["updated_at"] if r else None}}


class TokenIn(BaseModel):
    token: str = Field(default="", max_length=4000)


@router.put("/accounts/makerworld")
async def set_makerworld(body: TokenIn, user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    """Store the token of your own Bambu account (empty = remove). Checked with Bambu first."""
    token = body.token.strip()
    if token.lower().startswith("bearer "):
        token = token[7:].strip()
    if token:
        if not re.fullmatch(r"[\x21-\x7e]{20,4000}", token):
            raise HTTPException(400, {"code": "makerworld_token_rejected"})
        try:
            r = await net.client().get(
                BAMBU_PROFILE, headers={"User-Agent": UA, "Authorization": f"Bearer {token}"}, timeout=TIMEOUT
            )
        except httpx.HTTPError:
            raise HTTPException(502, {"code": "link_unreachable"}) from None
        if r.status_code != 200:
            raise HTTPException(400, {"code": "makerworld_token_rejected"})
        try:
            name = (r.json() or {}).get("name") or ""
        except ValueError:
            name = ""
    set_secret(conn, user["id"], "makerworld_token", token or None)
    out = accounts(user, conn)
    if token:
        out["makerworld"]["name"] = str(name)[:100]
    return out
