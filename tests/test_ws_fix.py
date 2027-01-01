import asyncio
import pathlib
import sys
import threading
import unittest

PYTHON_DIR = pathlib.Path(__file__).resolve().parents[1] / "app" / "src" / "main" / "python"
if str(PYTHON_DIR) not in sys.path:
    sys.path.insert(0, str(PYTHON_DIR))

import ws_fix


class FakeTransport:
    def __init__(self):
        self.aborted = False

    def abort(self):
        self.aborted = True


class FakeSocket:
    def __init__(self):
        self.transport = FakeTransport()


class FakeServer:
    def __init__(self, bind_host, active_user_id="user-1"):
        self.MC_HOST = bind_host
        self.ACTIVE_USER_ID = active_user_id
        self.state_lock = threading.RLock()
        self.mc_socket = FakeSocket()
        self.original_socket = self.mc_socket
        self.serve_kwargs = None

        async def minecraft_handler(websocket, *args):
            self.mc_socket = websocket
            websocket.close_code = 1000
            return "connected"

        def serve(*args, **kwargs):
            self.serve_kwargs = kwargs
            return "server-started"

        self.minecraft_handler = minecraft_handler
        self.serve = serve


class MinecraftWebSocketReconnectTests(unittest.TestCase):
    def test_lan_connection_replaces_previous_socket(self):
        server = FakeServer("0.0.0.0")
        ws_fix.apply(server)
        new_socket = FakeSocket()

        result = asyncio.run(server.minecraft_handler(new_socket))

        self.assertEqual(result, "connected")
        self.assertTrue(server.original_socket.transport.aborted)
        self.assertIs(server.mc_socket, new_socket)
        self.assertEqual(server.voxellive_ws_diagnostics["handshake_count"], 1)
        self.assertFalse(server.voxellive_ws_diagnostics["active"])
        self.assertEqual(server.voxellive_ws_diagnostics["last_close_code"], 1000)

    def test_loopback_connection_still_replaces_previous_socket(self):
        server = FakeServer("127.0.0.1")
        ws_fix.apply(server)
        new_socket = FakeSocket()

        asyncio.run(server.minecraft_handler(new_socket))

        self.assertTrue(server.original_socket.transport.aborted)
        self.assertIs(server.mc_socket, new_socket)

    def test_unauthenticated_connection_does_not_abort_existing_socket(self):
        server = FakeServer("0.0.0.0", active_user_id=None)
        ws_fix.apply(server)
        new_socket = FakeSocket()

        asyncio.run(server.minecraft_handler(new_socket))

        self.assertFalse(server.original_socket.transport.aborted)
        self.assertIs(server.mc_socket, new_socket)

    def test_ping_timeout_is_preserved(self):
        server = FakeServer("0.0.0.0")
        ws_fix.apply(server)

        result = server.serve("0.0.0.0", 6464, ping_timeout=10)

        self.assertEqual(result, "server-started")
        self.assertEqual(server.serve_kwargs["ping_timeout"], 60)


if __name__ == "__main__":
    unittest.main(verbosity=2)
