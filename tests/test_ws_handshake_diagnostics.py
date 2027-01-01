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
        self.protocol = SimpleNamespace(
            handshake_exc=None,
            parser_exc=None,
            state=SimpleNamespace(name="CONNECTING"),
            close_rcvd=None,
        )

    def connection_made(self, transport):
        self.transport = transport

    def data_received(self, data):
        self.last_data = data

    def process_event(self, event):
        self.request = event
        return event

    def connection_lost(self, exc):
        self.lost_error = exc


class FakeRequest:
    path = "/?private=do-not-expose"

    class Headers(dict):
        pass

    headers = Headers({
        "Upgrade": "websocket",
        "Connection": "Upgrade",
        "Sec-WebSocket-Version": "13",
        "Cookie": "secret-cookie",
        "Authorization": "Bearer secret-token",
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

    def test_parsed_request_is_counted_before_process_request(self):
        with patch.dict(sys.modules, install_fake_websockets()):
            self.server.serve("127.0.0.1", 6464)

        kwargs = self.server.serve_kwargs
        diagnostics = self.server.voxellive_ws_diagnostics
        connection = kwargs["create_connection"]()
        connection.connection_made(FakeTransport())
        connection.data_received(
            b"GET /?private=secret HTTP/1.1\r\n"
            b"Upgrade: websocket\r\nConnection: Upgrade\r\n\r\n"
        )
        connection.process_event(FakeRequest())

        self.assertEqual(diagnostics["tcp_accept_count"], 1)
        self.assertEqual(diagnostics["request_count"], 1)
        self.assertEqual(diagnostics["last_request_path"], "/")
        self.assertEqual(diagnostics["process_request_count"], 0)

        result = asyncio.run(kwargs["process_request"](connection, FakeRequest()))
        self.assertIsNone(result)
        self.assertEqual(diagnostics["request_count"], 1)
        self.assertEqual(diagnostics["process_request_count"], 1)
        self.assertEqual(diagnostics["last_request_upgrade"], "websocket")
        self.assertEqual(diagnostics["last_request_connection"], "Upgrade")
        self.assertEqual(diagnostics["last_request_version"], "13")
        self.assertNotIn("secret", repr(diagnostics).lower())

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

    def test_bytes_without_parsed_request_are_counted(self):
        with patch.dict(sys.modules, install_fake_websockets()):
            self.server.serve("127.0.0.1", 6464)

        connection = self.server.serve_kwargs["create_connection"]()
        connection.connection_made(FakeTransport())
        connection.data_received(b"GET / HTTP/1.1\r\n")
        connection.connection_lost(None)

        diagnostics = self.server.voxellive_ws_diagnostics
        self.assertEqual(diagnostics["data_received_bytes"], len(b"GET / HTTP/1.1\r\n"))
        self.assertEqual(diagnostics["request_count"], 0)
        self.assertEqual(diagnostics["pre_http_data_connection_count"], 1)
        self.assertEqual(diagnostics["no_data_connection_count"], 0)

    def test_status_snapshot_exposes_safe_request_and_frame_fields(self):
        diagnostics = {
            "tcp_accept_count": 2,
            "request_count": 1,
            "process_request_count": 0,
            "raw_capture_bytes": 162,
            "http_header_complete": True,
            "wire_request_method": "GET",
            "wire_request_path": "/",
            "wire_request_http_version": "HTTP/1.1",
            "wire_request_header_names": "connection,host,upgrade",
            "wire_request_header_bytes": 162,
            "wire_request_extra_bytes": 0,
            "wire_request_upgrade": "websocket",
            "wire_request_connection": "Upgrade",
            "wire_request_version": "13",
            "wire_ws_frame_present": True,
            "wire_ws_frame_opcode": 8,
            "wire_ws_frame_masked": True,
            "wire_ws_frame_payload_length": 2,
            "wire_ws_close_code": 1005,
            "wire_ws_close_code_valid": False,
            "last_protocol_error": "ProtocolError: invalid status code",
            "last_protocol_error_stage": "connection_lost",
        }
        backend = SimpleNamespace(
            state={"tiktok_status": "disconnected", "minecraft_connected": False},
            voxellive_ws_diagnostics=diagnostics,
            voxellive_ws_diagnostics_lock=threading.RLock(),
        )
        bridge = local_launcher._AndroidStatusBridge()
        bridge.server = backend
        snapshot = bridge._snapshot()

        self.assertEqual(snapshot["minecraft_ws_tcp_accept_count"], 2)
        self.assertEqual(snapshot["minecraft_ws_request_count"], 1)
        self.assertEqual(snapshot["minecraft_ws_process_request_count"], 0)
        self.assertEqual(snapshot["minecraft_ws_wire_request_path"], "/")
        self.assertEqual(snapshot["minecraft_ws_wire_ws_close_code"], 1005)
        self.assertFalse(snapshot["minecraft_ws_wire_ws_close_code_valid"])
        self.assertEqual(
            snapshot["minecraft_ws_last_protocol_error"],
            "ProtocolError: invalid status code",
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
