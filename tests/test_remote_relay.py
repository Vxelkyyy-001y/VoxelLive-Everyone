import json
import pathlib
import tempfile
import unittest

PYTHON_DIR = pathlib.Path(__file__).resolve().parents[1] / "app" / "src" / "main" / "python"
import sys
if str(PYTHON_DIR) not in sys.path:
    sys.path.insert(0, str(PYTHON_DIR))

import remote_relay


class RemoteRelayTests(unittest.TestCase):
    def test_config_generates_unique_room_and_persists_host_token(self):
        with tempfile.TemporaryDirectory() as temp:
            path = pathlib.Path(temp) / "remote_websocket.json"
            first = remote_relay._load_or_create_config(path, remote_relay.DEFAULT_RELAY_URL)
            second = remote_relay._load_or_create_config(path, remote_relay.DEFAULT_RELAY_URL)
            self.assertEqual(first["room_id"], second["room_id"])
            self.assertEqual(first["host_token"], second["host_token"])
            self.assertEqual(len(first["room_id"]), 32)
            self.assertGreaterEqual(len(first["host_token"]), 32)

    def test_different_installations_get_different_room_ids(self):
        with tempfile.TemporaryDirectory() as temp:
            first = remote_relay._load_or_create_config(
                pathlib.Path(temp) / "device-a" / "remote_websocket.json",
                remote_relay.DEFAULT_RELAY_URL,
            )
            second = remote_relay._load_or_create_config(
                pathlib.Path(temp) / "device-b" / "remote_websocket.json",
                remote_relay.DEFAULT_RELAY_URL,
            )
            self.assertNotEqual(first["room_id"], second["room_id"])
            self.assertNotEqual(first["host_token"], second["host_token"])

    def test_snapshot_builds_public_wss_connect_command(self):
        manager = remote_relay.RemoteRelayManager()
        manager.config = {
            "room_id": "a" * 32,
            "host_token": "not-exposed-in-snapshot-" + ("x" * 32),
            "relay_url": remote_relay.DEFAULT_RELAY_URL,
        }
        snapshot = manager.snapshot()
        self.assertTrue(snapshot["join_url"].startswith("wss://"))
        self.assertEqual(snapshot["connect_command"], "/connect " + snapshot["join_url"])
        self.assertNotIn("host_token", snapshot)
        self.assertNotIn(manager.config["host_token"], json.dumps(snapshot))

    def test_binary_frame_encoding_round_trip(self):
        payload = b"\x00Minecraft\xff\x01"
        packet = remote_relay._encode_payload("peer-1", payload)
        self.assertTrue(packet["binary"])
        self.assertEqual(remote_relay._decode_payload(packet), payload)

    def test_text_frame_encoding_round_trip(self):
        payload = "VoxelLive remote test ✓"
        packet = remote_relay._encode_payload("peer-1", payload)
        self.assertFalse(packet["binary"])
        self.assertEqual(remote_relay._decode_payload(packet), payload)

    def test_remote_relay_url_rejects_public_plain_http(self):
        with self.assertRaises(ValueError):
            remote_relay._normalise_base_url("http://relay.example.com")


if __name__ == "__main__":
    unittest.main(verbosity=2)
