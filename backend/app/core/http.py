"""Connections to outside services, kept open between calls.

A new httpx.AsyncClient for every call means a new TLS handshake with Notion, Google or Todoist
each time, often longer than the answer itself. client() gives a plugin a client that is as cheap
to make and close as before, over connections shared by the whole backend:

    async with http.client(base_url=BASE, headers={...}) as c:
        r = await c.get("/pages")

Only the connections are shared. Headers, tokens and cookies belong to each client, so spaces and
plugins never see each other's."""

import asyncio
import urllib.request
from weakref import WeakKeyDictionary

import httpx

# Idle connections close after this long. Below the 60 s after which common load balancers drop
# them, so a call doesn't pick a connection the service is about to close.
KEEP_IDLE = 50.0

_pools: WeakKeyDictionary[asyncio.AbstractEventLoop, httpx.AsyncHTTPTransport] = WeakKeyDictionary()


class _Shared(httpx.AsyncBaseTransport):
    """The shared connections, as one client's transport: closing that client leaves them open."""

    def __init__(self, pool: httpx.AsyncHTTPTransport):
        self._pool = pool

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        return await self._pool.handle_async_request(request)

    async def aclose(self) -> None:
        pass


def client(base_url: str = "", timeout: float = 30, headers: dict[str, str] | None = None) -> httpx.AsyncClient:
    """An httpx.AsyncClient over the shared connections. Call it from async code."""
    if urllib.request.getproxies():  # httpx only follows HTTPS_PROXY and friends with its own transport
        return httpx.AsyncClient(base_url=base_url, timeout=timeout, headers=headers)
    loop = asyncio.get_running_loop()
    pool = _pools.get(loop)
    if pool is None:
        pool = _pools[loop] = httpx.AsyncHTTPTransport(
            limits=httpx.Limits(max_connections=100, max_keepalive_connections=20, keepalive_expiry=KEEP_IDLE))
    return httpx.AsyncClient(base_url=base_url, timeout=timeout, headers=headers, transport=_Shared(pool))


async def close() -> None:
    """Closes this event loop's connections (the backend is stopping)."""
    pool = _pools.pop(asyncio.get_running_loop(), None)
    if pool is not None:
        await pool.aclose()
