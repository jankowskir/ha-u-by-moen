import asyncio
import importlib.util
import json
import pathlib
import sys
import types
import unittest
from unittest.mock import AsyncMock, MagicMock

ROOT = pathlib.Path(__file__).resolve().parents[1] / "custom_components" / "u_by_moen"
package = types.ModuleType("moen_test")
package.__path__ = [str(ROOT)]
sys.modules["moen_test"] = package
from moen_test.api import MoenApi, MoenApiError, PUSHER_CHANNEL_PREFIX

class ConnectionTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.api = MoenApi("test", "test", MagicMock())
        self.api._should_run = True
        self.api._running = True
        self.api._socket_id = "1.2"
        self.api._ws = MagicMock()
        self.api._ws.closed = False
        self.api._ws.send_json = AsyncMock()
        self.api._ws.close = AsyncMock()
        self.channel = PUSHER_CHANNEL_PREFIX + "test"
        self.api._subscribed_channels[self.channel] = True

    async def test_ping(self):
        await self.api._process_message(json.dumps({"event": "pusher:ping"}))
        self.api._ws.send_json.assert_awaited_once_with({"event": "pusher:pong", "data": {}})

    async def test_single_control(self):
        await self.api.send_control_event("test", "shower_set", {})
        self.api._ws.send_json.assert_awaited_once()

    async def test_uncertain_delivery_not_replayed(self):
        self.api._ws.send_json.side_effect = OSError("network")
        with self.assertRaises(MoenApiError):
            await self.api.send_control_event("test", "shower_set", {})
        self.api._ws.send_json.assert_awaited_once()

    async def test_no_send_without_connection(self):
        self.api._ensure_connected = AsyncMock(return_value=False)
        self.api._schedule_reconnect = MagicMock()
        with self.assertRaises(MoenApiError):
            await self.api.send_control_event("test", "shower_set", {})
        self.api._ws.send_json.assert_not_awaited()

    async def test_no_send_without_subscription(self):
        self.api._subscribed_channels.clear()
        self.api._wait_for_subscription = AsyncMock(return_value=False)
        with self.assertRaises(MoenApiError):
            await self.api.send_control_event("test", "shower_set", {})
        self.api._ws.send_json.assert_not_awaited()

    async def test_subscription_ack(self):
        self.api._subscribed_channels.clear()
        await self.api._process_message(json.dumps({"event": "pusher_internal:subscription_succeeded", "channel": self.channel}))
        self.assertTrue(await self.api._wait_for_subscription(self.channel))

    async def test_recovery_observes_new_connection(self):
        self.api._channel_callbacks[self.channel] = MagicMock()
        async def close_and_recover():
            self.api._connection_count += 1
        self.api._ws.close.side_effect = close_and_recover
        elapsed = await self.api.test_connection_recovery()
        self.assertGreaterEqual(elapsed, 0)
        self.api._ws.close.assert_awaited_once()
        self.api._ws.send_json.assert_not_awaited()

    async def test_recovery_refuses_disconnected_socket(self):
        self.api._running = False
        with self.assertRaises(MoenApiError):
            await self.api.test_connection_recovery()
        self.api._ws.close.assert_not_awaited()

if __name__ == "__main__":
    unittest.main()
