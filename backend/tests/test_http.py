"""Shared connections to outside services (core/http.py)."""

import asyncio

import pytest

from app.core import http


@pytest.fixture(autouse=True)
def no_proxy(monkeypatch):
    monkeypatch.setattr(http.urllib.request, "getproxies", lambda: {})


def test_calls_share_a_connection_but_not_headers():
    opened, auths = [], []

    async def serve(reader, writer):
        opened.append(1)
        while True:
            head = await reader.readuntil(b"\r\n\r\n")
            auths.append(next(line for line in head.decode().split("\r\n") if line.lower().startswith("authorization")))
            writer.write(b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\nSet-Cookie: a=b\r\n\r\nok")
            await writer.drain()

    async def go():
        server = await asyncio.start_server(serve, "127.0.0.1", 0)
        base = f"http://127.0.0.1:{server.sockets[0].getsockname()[1]}"
        for who in ("one", "two"):
            async with http.client(base_url=base, headers={"Authorization": who}) as c:
                assert not c.cookies
                assert (await c.get("/x")).text == "ok"
        await http.close()
        server.close()

    asyncio.run(go())
    assert len(opened) == 1
    assert [a.split(": ")[1] for a in auths] == ["one", "two"]


def test_a_proxy_from_the_environment_still_works(monkeypatch):
    monkeypatch.setattr(http.urllib.request, "getproxies", lambda: {"https": "http://proxy.example:3128"})
    monkeypatch.setenv("HTTPS_PROXY", "http://proxy.example:3128")

    async def go():
        async with http.client(base_url="https://api.example.com") as c:
            assert not isinstance(c._transport, http._Shared) and c._mounts

    asyncio.run(go())
