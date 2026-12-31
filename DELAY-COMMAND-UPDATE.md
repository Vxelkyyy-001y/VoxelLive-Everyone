# VoxelLive `/delay` command update

Gift Rule command groups now support the internal `/delay <milliseconds>` instruction.

Example:

```text
/delay 2000
/summon tnt
```

VoxelLive waits two seconds, then sends `/summon tnt` to Minecraft. The `/delay` line itself is not sent to Minecraft. Each delay applies to the next command only. Consecutive delay directives are added together. The maximum is 300,000 ms per directive and 600,000 ms queued in a group.

Implementation is in `app/src/main/python/local_launcher.py`; regression coverage is in `tests/test_command_delay.py`.

Verification performed locally: `python -m unittest discover -s tests -v` (43 tests passed) and Python bytecode compilation for the changed runtime/test files. An Android APK build and an actual TikTok LIVE + Minecraft device test have not been performed here.
