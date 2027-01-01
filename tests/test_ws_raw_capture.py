import pathlib
import sys
import unittest

PYTHON_DIR = pathlib.Path(__file__).resolve().parents[1] / "app" / "src" / "main" / "python"
if str(PYTHON_DIR) not in sys.path:
    sys.path.insert(0, str(PYTHON_DIR))

import ws_fix


class RawWebSocketDiagnosticsTests(unittest.TestCase):
    def test_http_request_summary_redacts_query_and_sensitive_header_values(self):
        raw = (
            b"GET /?session=secret HTTP/1.1\r\n"
            b"Host: localhost:6464\r\n"
            b"Upgrade: websocket\r\n"
            b"Connection: Upgrade\r\n"
            b"Sec-WebSocket-Key: abcdefghijklmnop\r\n"
            b"Sec-WebSocket-Version: 13\r\n"
            b"Cookie: session=very-secret\r\n"
            b"Authorization: Bearer very-secret\r\n"
            b"\r\n"
        )
        result = ws_fix._summarize_http_and_frame(raw)
        self.assertTrue(result["http_header_complete"])
        self.assertEqual(result["wire_request_method"], "GET")
        self.assertEqual(result["wire_request_path"], "/")
        self.assertEqual(result["wire_request_http_version"], "HTTP/1.1")
        self.assertEqual(result["wire_request_upgrade"], "websocket")
        self.assertEqual(result["wire_request_connection"], "Upgrade")
        self.assertEqual(result["wire_request_version"], "13")
        self.assertIn("cookie", result["wire_request_header_names"])
        self.assertNotIn("secret", repr(result).lower())
        self.assertNotIn("abcdefghijklmnop", repr(result))

    def test_partial_http_request_is_marked_incomplete(self):
        result = ws_fix._summarize_http_and_frame(b"GET /?token=secret HTTP/1.1\r\nHost:")
        self.assertFalse(result["http_header_complete"])
        self.assertEqual(result["wire_request_method"], "GET")
        self.assertEqual(result["wire_request_path"], "/")

    def test_invalid_masked_close_frame_code_is_detected_after_http_headers(self):
        # Masked client close frame carrying reserved code 1005.
        close_frame = bytes([0x88, 0x82, 0x01, 0x02, 0x03, 0x04, 0x02, 0xEF])
        raw = (
            b"GET /? HTTP/1.1\r\n"
            b"Upgrade: websocket\r\n"
            b"Connection: Upgrade\r\n"
            b"Sec-WebSocket-Version: 13\r\n"
            b"\r\n"
            + close_frame
        )
        result = ws_fix._summarize_http_and_frame(raw)
        self.assertTrue(result["http_header_complete"])
        self.assertTrue(result["wire_ws_frame_present"])
        self.assertEqual(result["wire_ws_frame_opcode"], 8)
        self.assertTrue(result["wire_ws_frame_masked"])
        self.assertEqual(result["wire_ws_close_code"], 1005)
        self.assertFalse(result["wire_ws_close_code_valid"])

    def test_valid_masked_close_frame_code_is_detected(self):
        # Masked client close frame carrying normal code 1000.
        mask = bytes([1, 2, 3, 4])
        code = bytes([0x03 ^ mask[0], 0xE8 ^ mask[1]])
        close_frame = bytes([0x88, 0x82]) + mask + code
        raw = b"GET / HTTP/1.1\r\nUpgrade: websocket\r\n\r\n" + close_frame
        result = ws_fix._summarize_http_and_frame(raw)
        self.assertEqual(result["wire_ws_close_code"], 1000)
        self.assertTrue(result["wire_ws_close_code_valid"])

    def test_query_and_header_secrets_are_never_returned(self):
        raw = (
            b"GET /?token=DO_NOT_LEAK HTTP/1.1\r\n"
            b"Cookie: DO_NOT_LEAK\r\n"
            b"Authorization: DO_NOT_LEAK\r\n\r\n"
        )
        result = ws_fix._summarize_http_and_frame(raw)
        text = repr(result)
        self.assertNotIn("DO_NOT_LEAK", text)
        self.assertNotIn("token", text)


if __name__ == "__main__":
    unittest.main(verbosity=2)
