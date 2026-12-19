"""Shared HTTP client (code audit E7).

``client()`` is one ``httpx.AsyncClient`` for the app's outgoing calls that don't belong to a printer adapter
(model import, Spoolman, failure detection): one connection pool instead of a new connection and TLS handshake per
call. Every call passes its own timeout. It keeps no cookies, so nothing a site sets for one import or user reaches
the next. Opened on first use, closed by ``close()`` in the lifespan.
"""

import asyncio
import http.cookiejar

import httpx

DEFAULT_TIMEOUT = httpx.Timeout(30.0, connect=10.0)


class _NoCookies(http.cookiejar.DefaultCookiePolicy):
    def set_ok(self, cookie, request):
        return False

    def return_ok(self, cookie, request):
        return False


_client: httpx.AsyncClient | None = None
_loop: asyncio.AbstractEventLoop | None = None


def client() -> httpx.AsyncClient:
    """The shared client; a new one if the old one is closed or belongs to another event loop (tests)."""
    global _client, _loop
    loop = asyncio.get_running_loop()
    if _client is None or _client.is_closed or _loop is not loop:
        _client = httpx.AsyncClient(
            timeout=DEFAULT_TIMEOUT,
            follow_redirects=False,
            cookies=http.cookiejar.CookieJar(policy=_NoCookies()),
        )
        _loop = loop
    return _client


async def close() -> None:
    global _client, _loop
    c, _client, _loop = _client, None, None
    if c is not None and not c.is_closed:
        await c.aclose()
