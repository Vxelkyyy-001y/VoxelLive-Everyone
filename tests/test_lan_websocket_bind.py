import pathlib
import socket
import sys
import unittest

PYTHON_DIR = pathlib.Path(__file__).resolve().parents[1] / "app" / "src" / "main" / "python"
if str(PYTHON_DIR) not in sys.path:
    sys.path.insert(0, str(PYTHON_DIR))

import local_launcher


class MinecraftWebSocketBindTests(unittest.TestCase):
    def test_android_default_is_loopback_only(self):
        self.assertEqual(local_launcher._resolve_minecraft_bind_host({}), "127.0.0.1")

    def test_windows_default_allows_lan_clients(self):
        self.assertEqual(
            local_launcher._resolve_minecraft_bind_host({"VOXELLIVE_DESKTOP": "1"}),
            "0.0.0.0",
        )

    def test_explicit_bind_host_is_preserved(self):
        self.assertEqual(
            local_launcher._resolve_minecraft_bind_host(
                {"VOXELLIVE_MC_HOST": "192.168.1.9", "VOXELLIVE_DESKTOP": "1"}
            ),
            "192.168.1.9",
        )

    def test_port_selector_skips_a_port_already_in_use(self):
        occupied = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        occupied.bind(("127.0.0.1", 0))
        occupied.listen(1)
        try:
            busy_port = occupied.getsockname()[1]
            selected = local_launcher._select_available_minecraft_port(
                preferred_port=busy_port,
                max_attempts=20,
            )
            self.assertNotEqual(selected, busy_port)
            self.assertGreaterEqual(selected, 1024)
        finally:
            occupied.close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
