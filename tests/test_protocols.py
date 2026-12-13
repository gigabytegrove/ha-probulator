import asyncio
import unittest

import _bootstrap  # noqa: F401
from aiohttp import web

from custom_components.ha_probulator.protocols import (
    async_protocol_probe,
    normalize_protocol_options,
)


class ProtocolTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.runner = None
        self.server = None

    async def asyncTearDown(self):
        if self.runner:
            await self.runner.cleanup()
        if self.server:
            self.server.close()
            await self.server.wait_closed()

    async def http_server(self):
        app = web.Application()

        async def health(_):
            return web.json_response({"status": "healthy", "ready": True})

        async def redirect(_):
            raise web.HTTPFound("/health")

        async def oversized(_):
            return web.Response(text="x" * 300000)

        async def websocket(request):
            ws = web.WebSocketResponse()
            await ws.prepare(request)
            async for _ in ws:
                pass
            return ws

        app.router.add_get("/health", health)
        app.router.add_get("/redirect", redirect)
        app.router.add_get("/oversized", oversized)
        app.router.add_get("/socket", websocket)
        self.runner = web.AppRunner(app)
        await self.runner.setup()
        site = web.TCPSite(self.runner, "127.0.0.1", 0)
        await site.start()
        return self.runner.addresses[0][1]

    async def probe(self, port, kind, **kwargs):
        return await async_protocol_probe(
            "127.0.0.1",
            port,
            timeout=1,
            retries=0,
            retry_delay=0,
            options={"probe_type": kind, **kwargs},
        )

    async def test_http(self):
        port = await self.http_server()
        result = await self.probe(
            port,
            "http",
            probe_path="/health",
            json_pointer="/ready",
            json_expected="true",
        )
        self.assertTrue(result.success, result)
        self.assertEqual(result.details["http_status"], 200)
        mismatch = await self.probe(
            port, "http", probe_path="/health", json_pointer="/ready", json_expected="1"
        )
        self.assertEqual(mismatch.error, "http_json_mismatch")
        self.assertEqual(
            (await self.probe(port, "http", probe_path="/missing")).error,
            "http_status_mismatch",
        )
        self.assertEqual(
            (await self.probe(port, "http", probe_path="/redirect")).error,
            "http_status_mismatch",
        )
        self.assertEqual(
            (
                await self.probe(
                    port, "http", probe_path="/oversized", http_contains="x"
                )
            ).error,
            "response_too_large",
        )
        self.assertTrue((await self.probe(port, "ws", probe_path="/socket")).success)
        self.assertFalse((await self.probe(port, "ws", probe_path="/redirect")).success)

    async def test_ssh(self):
        async def handle(reader, writer):
            writer.write(b"SSH-2.0-Test\r\n")
            await writer.drain()
            writer.close()
            await writer.wait_closed()

        self.server = await asyncio.start_server(handle, "127.0.0.1", 0)
        self.assertTrue(
            (await self.probe(self.server.sockets[0].getsockname()[1], "ssh")).success
        )

    async def test_smtp(self):
        async def handle(reader, writer):
            writer.write(b"220-test\r\n220 ready\r\n")
            await writer.drain()
            writer.close()
            await writer.wait_closed()

        self.server = await asyncio.start_server(handle, "127.0.0.1", 0)
        self.assertTrue(
            (await self.probe(self.server.sockets[0].getsockname()[1], "smtp")).success
        )

    async def test_timeout_and_retries(self):
        async def handle(reader, writer):
            await reader.read()
            writer.close()
            await writer.wait_closed()

        self.server = await asyncio.start_server(handle, "127.0.0.1", 0)
        result = await async_protocol_probe(
            "127.0.0.1",
            self.server.sockets[0].getsockname()[1],
            timeout=0.1,
            retries=1,
            retry_delay=0.01,
            options={"probe_type": "ssh"},
        )
        self.assertEqual(result.attempts, 2)
        self.assertEqual(result.error, "timeout")

    def test_validation(self):
        for options in [
            {"probe_type": "x"},
            {"probe_type": "http", "probe_path": "//other"},
            {"probe_type": "http", "http_status": float("nan")},
            {"probe_type": "udp", "udp_request_hex": "zz"},
            {"probe_type": "http", "json_pointer": "/a~3", "json_expected": "null"},
        ]:
            with self.subTest(options=options):
                self.assertTrue(normalize_protocol_options(options)[1])
        self.assertFalse(normalize_protocol_options({"probe_type": "dns"})[1])


if __name__ == "__main__":
    unittest.main()
