import asyncio
import pathlib
import sys
import threading
import types
import unittest
from types import SimpleNamespace
from unittest.mock import patch

PYTHON_DIR = pathlib.Path(__file__).resolve().parents[1] / "app" / "src" / "main" / "python"
if str(PYTHON_DIR) not in sys.path:
    sys.path.insert(0, str(PYTHON_DIR))

import local_launcher
import ws_fix


class FakeTransport:
    def get_extra_info(self, name):
        return ("127.0.0.1", 45678) if name == "peername" else None


class FakeConnection:
    def __init__(self):
        self.protocol = SimpleNamespace(handshake_exc=None, parser_exc=None)

    def connection_made(self, transport):
        self.transport = transport

    def data_received(self, data):
        self.last_data = data
        if bytes(data).startswith(b"GET "):
            self.protocol.handshake_exc = ValueError("simulated malformed HTTP header")

    def connection_lost(self, exc):
        self.lost_error = exc


class FakeRequest:
    path = "/"

    class Headers(dict):
        pass

    headers = Headers({
        "Upgrade": "websocket",
        "Connection": "Upgrade",
        "Sec-WebSocket-Version": "13",
    })


class FakeResponse:
    def __init__(self, status_code, reason_phrase):
        self.status_code = status_code
        self.reason_phrase = reason_phrase


class FakeServer:
    def __init__(self):
        self.ACTIVE_USER_ID = None
        self.state_lock = threading.RLock()
        self.mc_socket = None
        self.serve_kwargs = None

        async def minecraft_handler(websocket, *args):
            websocket.close_code = 1000
            websocket.close_reason = ""
            return "connected"

        def serve(*args, **kwargs):
            self.serve_kwargs = kwargs
            return "started"

        self.minecraft_handler = minecraft_handler
        self.serve = serve


def install_fake_websockets():
    root = types.ModuleType("websockets")
    root.__path__ = []
    asyncio_package = types.ModuleType("websockets.asyncio")
    asyncio_package.__path__ = []
    server_module = types.ModuleType("websockets.asyncio.server")
    server_module.ServerConnection = FakeConnection
    return {
        "websockets": root,
        "websockets.asyncio": asyncio_package,
        "websockets.asyncio.server": server_module,
    }


class WebSocketHandshakeDiagnosticsTests(unittest.TestCase):
    def setUp(self):
        self.server = FakeServer()
        ws_fix.apply(self.server)

    def test_counts_tcp_accept_http_request_and_rejected_upgrade(self):
        with patch.dict(sys.modules, install_fake_websockets()):
            self.server.serve("127.0.0.1", 6464)

        kwargs = self.server.serve_kwargs
        diagnostics = self.server.voxellive_ws_diagnostics
        self.assertTrue(diagnostics["instrumentation_installed"])

        connection = kwargs["create_connection"]()
        connection.connection_made(FakeTransport())
        self.assertEqual(diagnostics["tcp_accept_count"], 1)

        connection.data_received(b"GET / HTTP/1.1\\r\\n")
        self.assertEqual(diagnostics["data_received_chunks"], 1)
        self.assertGreater(diagnostics["data_received_bytes"], 0)
        self.assertEqual(diagnostics["last_data_kind"], "HTTP_GET")
        self.assertIn("ValueError: simulated malformed HTTP header", diagnostics["last_protocol_error"])
        self.assertEqual(diagnostics["last_protocol_error_stage"], "data_received")

        result = asyncio.run(kwargs["process_request"](connection, FakeRequest()))
        self.assertIsNone(result)
        self.assertEqual(diagnostics["request_count"], 1)
        self.assertEqual(diagnostics["last_request_path"], "/")
        self.assertEqual(diagnostics["last_request_upgrade"], "websocket")
        self.assertEqual(diagnostics["last_request_connection"], "Upgrade")
        self.assertEqual(diagnostics["last_request_version"], "13")

        asyncio.run(
            kwargs["process_response"](
                connection, FakeRequest(), FakeResponse(400, "Bad Request")
            )
        )
        self.assertEqual(diagnostics["last_response_status"], 400)
        self.assertEqual(diagnostics["last_response_reason"], "Bad Request")
        self.assertEqual(diagnostics["rejected_count"], 1)

        connection.connection_lost(None)
        self.assertEqual(diagnostics["empty_connection_count"], 0)

    def test_empty_tcp_connection_is_counted_without_http_request(self):
        with patch.dict(sys.modules, install_fake_websockets()):
            self.server.serve("127.0.0.1", 6464)

        connection = self.server.serve_kwargs["create_connection"]()
        connection.connection_made(FakeTransport())
        connection.connection_lost(None)

        diagnostics = self.server.voxellive_ws_diagnostics
        self.assertEqual(diagnostics["tcp_accept_count"], 1)
        self.assertEqual(diagnostics["request_count"], 0)
        self.assertEqual(diagnostics["empty_connection_count"], 1)
        self.assertEqual(diagnostics["no_data_connection_count"], 1)
        self.assertEqual(diagnostics["pre_http_data_connection_count"], 0)
        self.assertEqual(diagnostics["last_data_kind"], "NO_DATA")

    def test_bytes_received_but_http_request_not_parsed_is_distinguished(self):
        with patch.dict(sys.modules, install_fake_websockets()):
            self.server.serve("127.0.0.1", 6464)

        connection = self.server.serve_kwargs["create_connection"]()
        connection.connection_made(FakeTransport())
        connection.data_received(b"\x16\x03\x01\x00\x10")
        connection.connection_lost(None)

        diagnostics = self.server.voxellive_ws_diagnostics
        self.assertEqual(diagnostics["data_received_bytes"], 5)
        self.assertEqual(diagnostics["last_data_kind"], "NON_HTTP_OR_UNKNOWN")
        self.assertEqual(diagnostics["pre_http_data_connection_count"], 1)
        self.assertEqual(diagnostics["no_data_connection_count"], 0)
        self.assertEqual(diagnostics["request_count"], 0)

    def test_status_snapshot_exposes_diagnostic_stages(self):
        diagnostics = {
            "tcp_accept_count": 4,
            "empty_connection_count": 1,
            "no_data_connection_count": 1,
            "pre_http_data_connection_count": 2,
            "data_received_chunks": 3,
            "data_received_bytes": 64,
            "last_connection_data_bytes": 48,
            "last_data_kind": "HTTP_GET",
            "last_data_prefix_hex": "47455420",
            "request_count": 2,
            "rejected_count": 1,
            "last_tcp_peer": "127.0.0.1",
            "last_request_path": "/",
            "last_request_upgrade": "websocket",
            "last_request_connection": "Upgrade",
            "last_request_version": "13",
            "last_response_status": 400,
            "last_response_reason": "Bad Request",
            "last_transport_error": "",
            "last_protocol_error": "InvalidMessage: did not receive a valid HTTP request",
            "last_protocol_error_stage": "data_received",
            "pre_handshake_error": "",
            "instrumentation_error": "",
            "instrumentation_installed": True,
            "handshake_count": 0,
            "active": False,
            "last_close_code": -1,
            "last_close_reason": "",
            "last_error": "",
        }
        backend = SimpleNamespace(
            state={"tiktok_status": "disconnected", "minecraft_connected": False},
            voxellive_ws_diagnostics=diagnostics,
            voxellive_ws_diagnostics_lock=threading.RLock(),
        )
        bridge = local_launcher._AndroidStatusBridge()
        bridge.server = backend
        snapshot = bridge._snapshot()

        self.assertEqual(snapshot["minecraft_ws_tcp_accept_count"], 4)
        self.assertEqual(snapshot["minecraft_ws_empty_connection_count"], 1)
        self.assertEqual(snapshot["minecraft_ws_no_data_connection_count"], 1)
        self.assertEqual(snapshot["minecraft_ws_pre_http_data_connection_count"], 2)
        self.assertEqual(snapshot["minecraft_ws_data_received_chunks"], 3)
        self.assertEqual(snapshot["minecraft_ws_data_received_bytes"], 64)
        self.assertEqual(snapshot["minecraft_ws_last_data_kind"], "HTTP_GET")
        self.assertEqual(snapshot["minecraft_ws_last_data_prefix_hex"], "47455420")
        self.assertEqual(snapshot["minecraft_ws_request_count"], 2)
        self.assertEqual(snapshot["minecraft_ws_rejected_count"], 1)
        self.assertEqual(snapshot["minecraft_ws_last_response_status"], 400)
        self.assertEqual(
            snapshot["minecraft_ws_last_protocol_error"],
            "InvalidMessage: did not receive a valid HTTP request",
        )
        self.assertEqual(snapshot["minecraft_ws_last_protocol_error_stage"], "data_received")
        self.assertTrue(snapshot["minecraft_ws_instrumentation_installed"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
