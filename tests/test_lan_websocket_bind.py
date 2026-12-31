import pathlib
import sys
import unittest

PYTHON_DIR = pathlib.Path(__file__).resolve().parents[1] / "app" / "src" / "main" / "python"
if str(PYTHON_DIR) not in sys.path:
    sys.path.insert(0, str(PYTHON_DIR))

import local_launcher


class MinecraftWebSocketBindTests(unittest.TestCase):
    def test_default_bind_host_allows_same_wifi_devices(self):
        self.assertEqual(local_launcher._resolve_minecraft_bind_host({}), "0.0.0.0")

    def test_explicit_loopback_override_is_preserved(self):
        self.assertEqual(
            local_launcher._resolve_minecraft_bind_host({"VOXELLIVE_MC_HOST": "127.0.0.1"}),
            "127.0.0.1",
        )

    def test_empty_override_falls_back_to_lan_bind(self):
        self.assertEqual(
            local_launcher._resolve_minecraft_bind_host({"VOXELLIVE_MC_HOST": " "}),
            "0.0.0.0",
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
