import asyncio
import pathlib
import sys
import unittest

PYTHON_DIR = pathlib.Path(__file__).resolve().parents[1] / "app" / "src" / "main" / "python"
if str(PYTHON_DIR) not in sys.path:
    sys.path.insert(0, str(PYTHON_DIR))

import local_launcher


class FakeCommandBackend:
    def __init__(self):
        self.sent = []
        self.timestamps = []

    async def send_minecraft_command_async(self, command):
        self.sent.append(command)
        self.timestamps.append(asyncio.get_running_loop().time())
        return True

    async def dispatch_live_commands(self, commands):
        results = []
        for command in commands:
            results.append(await self.send_minecraft_command_async(command))
        return results


class CommandDelayTests(unittest.IsolatedAsyncioTestCase):
    def make_backend(self):
        backend = FakeCommandBackend()
        local_launcher._patch_follow_multiline(backend)
        sender_ok = local_launcher._patch_delayed_sender(backend, "send_minecraft_command_async")
        scope_ok = local_launcher._patch_delay_scope(backend, "dispatch_live_commands")
        self.assertTrue(sender_ok)
        self.assertTrue(scope_ok)
        return backend

    async def test_delay_waits_before_next_command_and_is_not_sent_to_minecraft(self):
        backend = self.make_backend()
        started = asyncio.get_running_loop().time()
        await backend.dispatch_live_commands(["/delay 80", "/summon tnt"])
        elapsed = asyncio.get_running_loop().time() - started

        self.assertEqual(backend.sent, ["/summon tnt"])
        self.assertGreaterEqual(elapsed, 0.07)

    async def test_several_delay_directives_accumulate_for_next_command_only(self):
        backend = self.make_backend()
        started = asyncio.get_running_loop().time()
        await backend.dispatch_live_commands(["/delay 35", "/delay 45", "/say done", "/say next"])
        elapsed = asyncio.get_running_loop().time() - started

        self.assertEqual(backend.sent, ["/say done", "/say next"])
        self.assertGreaterEqual(elapsed, 0.07)
        self.assertLess(elapsed, 0.5)

    async def test_pending_delay_does_not_leak_to_next_gift_group(self):
        backend = self.make_backend()
        await backend.dispatch_live_commands(["/delay 300"])

        started = asyncio.get_running_loop().time()
        await backend.dispatch_live_commands(["/say next gift"])
        elapsed = asyncio.get_running_loop().time() - started

        self.assertEqual(backend.sent, ["/say next gift"])
        self.assertLess(elapsed, 0.15)

    async def test_malformed_delay_is_consumed_and_not_sent_as_minecraft_command(self):
        backend = self.make_backend()
        await backend.dispatch_live_commands(["/delay nope", "/say continue"])
        self.assertEqual(backend.sent, ["/say continue"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
