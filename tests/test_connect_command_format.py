import pathlib
import sys
import tempfile
import unittest

PYTHON_DIR = pathlib.Path(__file__).resolve().parents[1] / "app" / "src" / "main" / "python"
if str(PYTHON_DIR) not in sys.path:
    sys.path.insert(0, str(PYTHON_DIR))

import local_launcher


class MinecraftConnectCommandFormatTests(unittest.TestCase):
    def test_updates_connect_host_and_selected_port_only(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            web = pathlib.Path(temp_dir) / "web"
            web.mkdir()
            (web / "index.html").write_text(
                '<code>/connect ws://localhost:6464</code>',
                encoding="utf-8",
            )
            (web / "app.js").write_text(
                'const command = "/connect ws://192.168.1.5:6464";\n'
                'const socket = new WebSocket("ws://127.0.0.1:8766/ws");',
                encoding="utf-8",
            )

            count = local_launcher._patch_minecraft_connect_commands(
                temp_dir, "localhost", 49231
            )

            self.assertEqual(count, 2)
            html = (web / "index.html").read_text(encoding="utf-8")
            script = (web / "app.js").read_text(encoding="utf-8")
            self.assertIn("/connect localhost:49231", html)
            self.assertIn("/connect localhost:49231", script)
            self.assertIn('new WebSocket("ws://127.0.0.1:8766/ws")', script)

    def test_missing_web_directory_is_safe(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            self.assertEqual(
                local_launcher._patch_minecraft_connect_commands(
                    temp_dir, "localhost", 49231
                ),
                0,
            )


if __name__ == "__main__":
    unittest.main(verbosity=2)
