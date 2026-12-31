import pathlib
import sys
import tempfile
import unittest

PYTHON_DIR = pathlib.Path(__file__).resolve().parents[1] / "app" / "src" / "main" / "python"
if str(PYTHON_DIR) not in sys.path:
    sys.path.insert(0, str(PYTHON_DIR))

import local_launcher


class MinecraftConnectCommandFormatTests(unittest.TestCase):
    def test_removes_scheme_only_from_displayed_connect_commands(self):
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

            count = local_launcher._patch_minecraft_connect_commands(temp_dir)

            self.assertEqual(count, 2)
            html = (web / "index.html").read_text(encoding="utf-8")
            script = (web / "app.js").read_text(encoding="utf-8")
            self.assertIn("/connect localhost:6464", html)
            self.assertIn("/connect 192.168.1.5:6464", script)
            self.assertIn('new WebSocket("ws://127.0.0.1:8766/ws")', script)

    def test_missing_web_directory_is_safe(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            self.assertEqual(
                local_launcher._patch_minecraft_connect_commands(temp_dir),
                0,
            )


if __name__ == "__main__":
    unittest.main(verbosity=2)
